# Obras do site a partir do Drive

Todo domingo, às 8h, a VPS lê a pasta de obras do Drive da M3. Se algo mudou desde a última leitura, abre um PR e avisa no celular. **O merge publica o site.** Sem mudança, não faz nada.

## O que a M3 preenche
Uma pasta `Projeto 15 - Nome`, com as fotos (`01.jpg`, `02.jpg`...; a primeira é a capa; JPG ou PNG) e um `info.txt`:

```
Título: Galpão Industrial
Cidade: Itu, SP
Ano: 2026
Situação: em andamento
Descrição: uma ou duas frases
Área: 84.000 m²
Vão livre: 25 m
Publicar: sim
```

- Título, cidade, ano e situação ("em andamento" ou "concluída") são obrigatórios. Outra medida pode entrar em linha própria e vira linha da ficha.
- Sem `Publicar: sim`, a obra não vai para o site.
- A pasta "4 obras principais" define só quais são as quatro da Home e a ordem (`1 - Projeto 11 ...`). Texto e fotos vêm da pasta original da obra.
- Subpastas não são lidas.

## Arquivos
- `sincronizar.py`: a rotina. `--ensaio` mostra o que mudaria, sem gravar nada.
- `leitura.json`: a última leitura. A comparação é com ela, e não com o site, para não desfazer textos ajustados à mão.
- `src/data/drive.json`: o que veio do Drive e vale por cima de `src/data/obras.ts`.

Pasta que some do Drive não tira a obra do ar: vira aviso.

## Na VPS (usuário `dev`)
- Agenda: `m3-drive.timer`. Rodar agora: `systemctl --user start m3-drive`. Log: `journalctl --user -u m3-drive`.
- Desligar: `systemctl --user disable --now m3-drive.timer`.
- Testes: `cd scripts/drive && python3 -m unittest`.
