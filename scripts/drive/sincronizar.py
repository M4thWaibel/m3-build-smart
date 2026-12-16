#!/usr/bin/env python3
"""Leva para o site as mudanças da pasta "Portifolio de projetos" do Drive da M3.

Compara o Drive com a ÚLTIMA LEITURA (scripts/drive/leitura.json), e não com o site: os textos do
site foram reescritos à mão e só mudam quando a M3 muda o dela. Havendo mudança, grava
src/data/drive.json e as fotos, confere o build e abre um PR. Nunca publica: quem publica é o merge.

Uso:
  sincronizar.py            a rotina inteira (timer de domingo na VPS)
  sincronizar.py --ensaio   mostra o que mudaria, sem gravar, enviar nem avisar
  sincronizar.py --iniciar  grava a leitura atual como ponto de partida, sem mudar o site

O repositório é público: nada de nome de pasta (traz o cliente) nem de link do Drive nos arquivos e no PR.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REMOTO = os.environ.get("M3_DRIVE_REMOTO", "google-drive")
DRIVE = "0ALA6Nu3urq6KUk9PVA"
PASTA = "Portifolio de projetos"
PRINCIPAIS = "4 obras principais"
RAMO = "drive-atualizacao"
MARCA = "Rotina-Drive: sim"
LEITURA = "scripts/drive/leitura.json"
DADOS = "src/data/drive.json"
FOTO = re.compile(r"^[\w .()\-]+\.(jpe?g|png)$", re.IGNORECASE)
CAMPOS = {"titulo", "cidade", "ano", "situacao", "descricao", "publicar"}
OBRIGATORIOS = ["titulo", "cidade", "ano", "situacao"]
NOMES = {"titulo": "título", "situacao": "situação", "descricao": "descrição"}


class Parar(Exception):
    """Algo que impede a rotina de continuar; vira aviso no celular."""


def chave(texto):
    sem_acento = unicodedata.normalize("NFD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def ordem_natural(nome):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in re.split(r"(\d+)", nome) if p]


# ---------------------------------------------------------------- leitura do Drive

def ler_info(texto):
    """O info.txt: `Rótulo: valor` por linha. Linha sem rótulo continua a anterior."""
    info = {"ficha": {}}
    atual = None
    for linha in texto.replace("﻿", "").splitlines():
        linha = linha.strip()
        if not linha:
            continue
        achado = re.match(r"^([^:]{1,40}):\s*(.*)$", linha)
        # Frase com dois-pontos dentro da descrição não é rótulo
        if achado and atual == "descricao" and chave(achado[1]) not in CAMPOS and len(achado[1].split()) > 3:
            achado = None
        if achado:
            rotulo, valor = achado[1].strip(), achado[2].strip()
            atual = chave(rotulo)
            if atual in CAMPOS:
                info[atual] = valor
            else:
                atual = rotulo
                info["ficha"][rotulo] = valor
        elif atual in CAMPOS:
            info[atual] = f"{info[atual]} {linha}".strip()
        elif atual:
            info["ficha"][atual] = f"{info['ficha'][atual]} {linha}".strip()
    return info


def situacao(valor):
    texto = chave(valor or "")
    if "andamento" in texto:
        return "em_andamento"
    if texto.startswith(("conclu", "entreg")):
        return "entregue"
    return None


def publicavel(info):
    return bool(info) and chave(info.get("publicar", "")) == "sim"


def montar_leitura(itens, ler_texto):
    """Transforma a listagem do rclone em {principais, obras}. Devolve também avisos e pastas de origem."""
    obras, principais, avisos, origem = {}, {}, [], {}
    for item in itens:
        partes = item["Path"].split("/")
        if not item["IsDir"]:
            continue
        if len(partes) == 1 and (n := re.match(r"^Projeto\s*(\d+)\b", partes[0], re.I)):
            numero = str(int(n[1]))
            if numero in obras:
                raise Parar(f"há duas pastas com o número {numero}")
            obras[numero] = {"info": None, "fotos": {}}
            origem[numero] = partes[0]
        elif len(partes) == 2 and partes[0] == PRINCIPAIS:
            if n := re.match(r"^(\d+)\s*-\s*Projeto\s*(\d+)\b", partes[1], re.I):
                principais[int(n[1])] = int(n[2])
    numero_da_pasta = {pasta: numero for numero, pasta in origem.items()}
    for item in itens:
        partes = item["Path"].split("/")
        # Só o que está direto na pasta da obra: subpasta ("Retirar essas fotos") fica de fora
        if item["IsDir"] or len(partes) != 2 or partes[0] not in numero_da_pasta:
            continue
        numero, nome = numero_da_pasta[partes[0]], partes[1]
        if nome.lower() == "info.txt":
            obras[numero]["info"] = ler_info(ler_texto(item["Path"]))
        elif nome.lower().endswith((".jpg", ".jpeg", ".png")):
            if FOTO.match(nome) and item.get("Hashes", {}).get("md5"):
                obras[numero]["fotos"][nome] = item["Hashes"]["md5"]
            else:
                avisos.append(f"Obra {numero}: uma foto foi ignorada por causa do nome do arquivo")
        elif nome.lower().endswith((".heic", ".webp", ".tif", ".tiff")):
            avisos.append(f"Obra {numero}: foto em {nome.rsplit('.', 1)[1].upper()} ignorada; o site usa JPG ou PNG")
    for obra in obras.values():
        obra["fotos"] = {n: obra["fotos"][n] for n in sorted(obra["fotos"], key=ordem_natural)}
    leitura = {
        "principais": [principais[i] for i in sorted(principais)],
        "obras": {n: obras[n] for n in sorted(obras, key=int)},
    }
    return leitura, avisos, origem


# ---------------------------------------------------------------- comparação

def resumo(info):
    ficha = {chave(r): v for r, v in info["ficha"].items()}
    medidas = []
    area = ficha.get("area") or ficha.get("area construida")
    if area:
        medidas.append(area)
    elif ficha.get("terreno"):
        medidas.append(f"Terreno de {ficha['terreno']}")
    if ficha.get("vao livre"):
        medidas.append(f"vão livre de {ficha['vao livre']}")
    texto = " com ".join(medidas)
    return f"{info['cidade']}. {texto[:1].upper() + texto[1:]}{', ' if texto else ''}{info['ano']}."


def faltando(info):
    falta = [NOMES.get(c, c) for c in OBRIGATORIOS if not info.get(c)]
    if info.get("situacao") and not situacao(info["situacao"]):
        falta.append('situação ("em andamento" ou "concluída")')
    return falta


def campos_da_obra(info, antes):
    """Os campos do site que mudaram. `antes` None = obra nova, vai tudo."""
    velho = antes or {"ficha": {}}
    mudou = {c for c in CAMPOS - {"publicar"} if info.get(c, "") != velho.get(c, "")}
    rotulos = [r for r in {**velho["ficha"], **info["ficha"]} if info["ficha"].get(r, "") != velho["ficha"].get(r, "")]
    campos = {c: info.get(c, "") for c in ["titulo", "cidade", "ano", "descricao"] if c in mudou}
    if "situacao" in mudou:
        campos["situacao"] = situacao(info["situacao"])
    if rotulos:
        # Valor vazio tira a linha da ficha
        campos["ficha"] = [{"rotulo": r, "valor": info["ficha"].get(r, "")} for r in rotulos]
        for r in rotulos:
            if chave(r) == "vao livre":
                valor = info["ficha"].get(r, "")
                campos["cota"] = f"vão livre {valor}" if valor else ""
    if mudou & {"cidade", "ano"} or rotulos:
        campos["resumo"] = resumo(info)
    if mudou & {"titulo", "cidade"}:
        campos["subtitulo"] = f"{info['titulo']} em {info['cidade']}."
    return campos, mudou | set(rotulos)


def slug(info, numero):
    base = re.sub(r"[^a-z0-9]+", "-", chave(f"{info['titulo']} {info['cidade'].split(',')[0]}")).strip("-")
    return f"{base}-{numero}"


def juntar_ficha(velha, nova):
    linhas = {linha["rotulo"]: linha for linha in velha}
    linhas.update({linha["rotulo"]: linha for linha in nova})
    return list(linhas.values())


def comparar(antes, agora, dados):
    """Devolve (leitura nova, dados novos, fotos a baixar, mudanças, avisos)."""
    conhecidas, atuais = antes["obras"], agora["obras"]
    sumidas = [n for n in conhecidas if n not in atuais]
    if len(sumidas) * 2 > len(conhecidas):
        raise Parar("mais da metade das obras sumiu do Drive; nada foi alterado")
    avisos = [f"Obra {n}: a pasta não está mais no Drive. O site continua mostrando a obra" for n in sumidas]
    leitura = {"principais": antes["principais"], "obras": dict(conhecidas)}
    dados = json.loads(json.dumps(dados))
    fotos, mudancas = [], []

    for numero, obra in atuais.items():
        velha, info = conhecidas.get(numero), obra["info"]
        if velha is None:
            if not publicavel(info):
                avisos.append(f'Projeto {numero}: fora do site até ter info.txt com "Publicar: sim"')
                continue
            falta = faltando(info) + ([] if obra["fotos"] else ["fotos"])
            if falta:
                avisos.append(f"Obra {numero} (nova): falta {', '.join(falta)}")
                continue
            campos, _ = campos_da_obra(info, None)
            dados["obras"][numero] = {"slug": slug(info, numero), "ficha": [], **campos, "fotos": list(obra["fotos"])}
            fotos += [(numero, f) for f in obra["fotos"]]
            mudancas.append(f"**Obra {numero}:** nova. {info['titulo']}, {info['cidade']}, {len(obra['fotos'])} foto(s)")
            leitura["obras"][numero] = obra
            continue

        lida = dict(velha)
        destino = dados["obras"].get(numero, {})
        if info is None and velha["info"]:
            avisos.append(f"Obra {numero}: o info.txt sumiu; mantive os dados anteriores")
        elif info and info != velha["info"]:
            falta = faltando(info)
            if falta:
                avisos.append(f"Obra {numero}: info.txt ignorado, falta {', '.join(falta)}")
            else:
                campos, quais = campos_da_obra(info, velha["info"])
                if "ficha" in campos:
                    campos["ficha"] = juntar_ficha(destino.get("ficha", []), campos["ficha"])
                destino.update(campos)
                if quais:
                    nomes = ", ".join(sorted(NOMES.get(q, q) for q in quais))
                    mudancas.append(f"**Obra {numero}:** texto atualizado ({nomes})")
                oculta = not publicavel(info)
                if oculta != bool(destino.get("oculta")):
                    destino["oculta"] = oculta
                    mudancas.append(f"**Obra {numero}:** {'sai do' if oculta else 'volta ao'} site, pelo campo Publicar")
                lida["info"] = info
        if obra["fotos"] != velha["fotos"]:
            if not obra["fotos"]:
                avisos.append(f"Obra {numero}: a pasta ficou sem fotos; mantive as atuais")
            else:
                novas = [f for f, md5 in obra["fotos"].items() if velha["fotos"].get(f) != md5]
                # Baixa todas, e não só as novas: no repositório as antigas podem ter outro nome
                fotos += [(numero, f) for f in obra["fotos"]]
                destino["fotos"] = list(obra["fotos"])
                mudancas.append(f"**Obra {numero}:** {len(obra['fotos'])} foto(s) na página, {len(novas)} nova(s) ou trocada(s)")
                if next(iter(obra["fotos"].values())) != next(iter(velha["fotos"].values()), None):
                    avisos.append(f"Obra {numero}: a capa mudou. Confira se a medida desenhada sobre a foto ainda vale")
                lida["fotos"] = obra["fotos"]
        if destino:
            dados["obras"][numero] = destino
        leitura["obras"][numero] = lida

    ordem = agora["principais"]
    if ordem != antes["principais"]:
        fora = [n for n in ordem if str(n) not in leitura["obras"] or dados["obras"].get(str(n), {}).get("oculta")]
        if len(ordem) != 4 or len(set(ordem)) != 4 or fora:
            avisos.append("As obras principais mudaram, mas a pasta não tem quatro obras numeradas e publicadas; mantive as atuais")
        else:
            dados["principais"] = leitura["principais"] = ordem
            mudancas.append(f"**Obras principais da Home:** agora {', '.join(map(str, ordem))}, nesta ordem")
    for n in dados["principais"]:
        if dados["obras"].get(str(n), {}).get("oculta"):
            raise Parar(f'a obra {n} está entre as principais e sem "Publicar: sim"; nada foi alterado')
    leitura["obras"] = {n: leitura["obras"][n] for n in sorted(leitura["obras"], key=int)}
    return leitura, dados, fotos, mudancas, avisos


# ---------------------------------------------------------------- mundo de fora

def rodar(*cmd, cwd=None, texto=True, limite=900):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=limite)
    if r.returncode:
        saida = (r.stderr or r.stdout).decode(errors="replace").strip()[-300:]
        raise Parar(f"falhou `{cmd[0]} {cmd[1]}`: {saida}")
    return r.stdout.decode("utf-8").strip() if texto else r.stdout


def rclone(*args, texto=True):
    return rodar("rclone", *args, "--drive-team-drive", DRIVE, "--drive-skip-gdocs", texto=texto)


def texto_do_drive(caminho):
    bruto = rclone("cat", f"{REMOTO}:{PASTA}/{caminho}", texto=False)
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252", errors="replace")


def ler_drive():
    itens = json.loads(rclone("lsjson", "-R", "--hash", "--max-depth", "2", f"{REMOTO}:{PASTA}"))
    leitura, avisos, origem = montar_leitura(itens, texto_do_drive)
    if not leitura["obras"]:
        raise Parar("nenhuma pasta de projeto encontrada no Drive")
    return leitura, avisos, origem


def avisar(titulo, mensagem, prioridade=5, link=None):
    print(f"[aviso] {titulo}: {mensagem}")
    arquivo = Path.home() / ".config/gotify/obra.token"
    if not arquivo.exists():
        return
    extras = {"client::display": {"contentType": "text/plain"}}
    if link:
        extras["client::notification"] = {"click": {"url": link}}
    corpo = json.dumps({"title": titulo, "message": mensagem, "priority": prioridade, "extras": extras}).encode()
    pedido = urllib.request.Request(
        os.environ.get("GOTIFY_URL", "https://gotify.mwaibel.com.br") + "/message", data=corpo,
        headers={"Content-Type": "application/json", "X-Gotify-Key": arquivo.read_text().strip()})
    try:
        urllib.request.urlopen(pedido, timeout=15).read()
    except OSError as erro:
        print(f"[aviso] o Gotify não respondeu: {erro}")


def gravar(caminho, conteudo):
    caminho.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def abrir(caminho):
    return json.loads(caminho.read_text(encoding="utf-8"))


def pasta_das_fotos(arvore, numero):
    achadas = sorted((arvore / "src/assets").glob(f"Projeto {numero} *"))
    pasta = achadas[0] if achadas else arvore / "src/assets" / f"Projeto {numero} obra"
    pasta.mkdir(exist_ok=True)
    return pasta


def ja_proposto(arvore):
    """O último PR da rotina, se aberto ou recusado, e se ele já traz exatamente estes dados."""
    lista = json.loads(rodar("gh", "pr", "list", "--head", RAMO, "--state", "all", "--limit", "1",
                             "--json", "number,state,url", cwd=arvore))
    if not lista or lista[0]["state"] == "MERGED":
        return None, False
    pr = lista[0]
    rodar("git", "fetch", "-q", "--force", "origin", f"refs/pull/{pr['number']}/head:refs/rotina/pr", cwd=arvore)
    igual = all(rodar("git", "rev-parse", f"refs/rotina/pr:{a}", cwd=arvore) ==
                rodar("git", "hash-object", a, cwd=arvore) for a in [DADOS, LEITURA])
    return pr, igual


def propor(arvore, agora, origem, avisos):
    leitura, dados, fotos, mudancas, outros = comparar(abrir(arvore / LEITURA), agora, abrir(arvore / DADOS))
    avisos = avisos + outros
    lista_de_avisos = "\n".join(f"- {a}" for a in avisos)
    if not mudancas:
        print("Nada mudou no Drive desde a última leitura.")
        if avisos:
            avisar("Site da M3: pendências no Drive", lista_de_avisos, 3)
        return
    gravar(arvore / DADOS, dados)
    gravar(arvore / LEITURA, leitura)
    pr, igual = ja_proposto(arvore)
    if pr and igual:
        if pr["state"] == "OPEN":
            avisar("Site da M3: PR esperando o seu merge", f"O PR #{pr['number']} segue aberto.", 4, pr["url"])
        else:
            print(f"O PR #{pr['number']} com estes mesmos dados foi fechado sem merge; não reabro.")
        return
    if pr and pr["state"] == "OPEN" and MARCA not in rodar("git", "log", "-1", "--format=%B", "refs/rotina/pr", cwd=arvore):
        avisar("Site da M3: há mudança nova no Drive",
               f"O PR #{pr['number']} tem commit feito à mão, então não mexi nele.", 5, pr["url"])
        return

    for numero, nome in fotos:
        bruto = rclone("cat", f"{REMOTO}:{PASTA}/{origem[numero]}/{nome}", texto=False)
        (pasta_das_fotos(arvore, numero) / nome).write_bytes(bruto)
    rodar("npm", "ci", "--no-audit", "--no-fund", cwd=arvore)
    rodar("node_modules/.bin/tsc", "--noEmit", "-p", "tsconfig.app.json", cwd=arvore)
    rodar("npm", "run", "build", cwd=arvore)

    corpo = "Mudanças encontradas na pasta de obras do Drive da M3.\n\n## O que muda no site\n"
    corpo += "\n".join(f"- {m}" for m in mudancas)
    if avisos:
        corpo += f"\n\n## Para conferir\n{lista_de_avisos}"
    corpo += "\n\nTipos e build conferidos na VPS. O merge publica o site.\n\nAberto pela rotina de domingo (`scripts/drive`)."
    rodar("git", "add", "src", LEITURA, cwd=arvore)
    rodar("git", "commit", "-q", "-m", f"Atualiza as obras conforme o Drive da M3\n\n{MARCA}", cwd=arvore)
    rodar("git", "push", "-q", "--force", "origin", f"HEAD:refs/heads/{RAMO}", cwd=arvore)
    if pr and pr["state"] == "OPEN":
        rodar("gh", "pr", "edit", str(pr["number"]), "--body", corpo, cwd=arvore)
        link = pr["url"]
    else:
        link = rodar("gh", "pr", "create", "--head", RAMO, "--base", "main",
                     "--title", "Obras atualizadas no Drive da M3", "--body", corpo, cwd=arvore)
    avisar("Site da M3: PR para o seu merge", "\n".join(m.replace("**", "") for m in mudancas), 6, link)


def principal(argumentos):
    agora, avisos, origem = ler_drive()
    if "--iniciar" in argumentos:
        gravar(REPO / LEITURA, agora)
        print(f"Ponto de partida: {len(agora['obras'])} obras.")
        return
    if "--ensaio" in argumentos:
        _, _, fotos, mudancas, outros = comparar(abrir(REPO / LEITURA), agora, abrir(REPO / DADOS))
        print("\n".join(["Mudanças:", *(mudancas or ["nenhuma"]), f"Fotos a baixar: {len(fotos)}",
                         "Avisos:", *(avisos + outros or ["nenhum"])]))
        return
    rodar("git", "fetch", "-q", "origin", "main", cwd=REPO)
    temporaria = Path(tempfile.mkdtemp(prefix="m3-drive-"))
    arvore = temporaria / "site"
    try:
        rodar("git", "worktree", "add", "-q", "--detach", str(arvore), "origin/main", cwd=REPO)
        propor(arvore, agora, origem, avisos)
    finally:
        shutil.rmtree(temporaria, ignore_errors=True)
        subprocess.run(["git", "worktree", "prune"], cwd=REPO, check=False)


if __name__ == "__main__":
    try:
        principal(sys.argv[1:])
    except Exception as erro:  # rotina sem ninguém olhando: toda falha vira aviso
        if "--ensaio" in sys.argv or "--iniciar" in sys.argv:
            raise
        avisar("Site da M3: a rotina do Drive falhou", str(erro)[:500], 7)
        sys.exit(1)
