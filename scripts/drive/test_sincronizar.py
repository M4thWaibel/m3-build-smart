"""Rodar: cd scripts/drive && python3 -m unittest"""
import copy
import unittest

import sincronizar as s

INFO = ("Título: Galpão\nCidade: Itu, SP\nAno: 2026\nSituação: em andamento\nDescrição:\n"
        "Área: 10 m²\nVão livre: 25 m\nPublicar: sim\n")


def obra(texto=INFO, fotos=None):
    return {"info": s.ler_info(texto) if texto else None, "fotos": fotos or {"01.jpg": "a"}}


class Rotina(unittest.TestCase):
    def setUp(self):
        self.antes = {"principais": [1, 2, 3, 4], "obras": {str(n): obra() for n in range(1, 6)}}
        self.dados = {"principais": [1, 2, 3, 4], "obras": {}}

    def com_obra(self, numero, texto=INFO, fotos=None):
        agora = copy.deepcopy(self.antes)
        agora["obras"][numero] = obra(texto, fotos)
        return s.comparar(self.antes, agora, self.dados)

    def test_le_acentos_continuacao_e_ficha(self):
        info = s.ler_info("\ufeffTITULO: A\nDescrição: linha um\nlinha dois\nPé-direito: 8 m")
        self.assertEqual((info["titulo"], info["descricao"], info["ficha"]),
                         ("A", "linha um linha dois", {"Pé-direito": "8 m"}))

    def test_sem_mudanca_nao_propoe_nada(self):
        _, dados, fotos, mudancas, avisos = s.comparar(self.antes, copy.deepcopy(self.antes), self.dados)
        self.assertEqual((dados, fotos, mudancas, avisos), (self.dados, [], [], []))

    def test_descricao_nova_muda_so_a_descricao(self):
        _, dados, *_ = self.com_obra("5", INFO.replace("Descrição:", "Descrição: Texto."))
        self.assertEqual(dados["obras"], {"5": {"descricao": "Texto."}})

    def test_medida_muda_ficha_cota_e_resumo(self):
        _, dados, *_ = self.com_obra("5", INFO.replace("25 m", "30 m"))
        self.assertEqual(dados["obras"]["5"], {
            "ficha": [{"rotulo": "Vão livre", "valor": "30 m"}], "cota": "vão livre 30 m",
            "resumo": "Itu, SP. 10 m² com vão livre de 30 m, 2026."})

    def test_resumo_aceita_area_construida(self):
        self.assertEqual(s.resumo(s.ler_info(INFO.replace("Área:", "Área construída:"))),
                         "Itu, SP. 10 m² com vão livre de 25 m, 2026.")

    def test_obra_nova_completa_entra(self):
        leitura, dados, fotos, _, _ = self.com_obra("15")
        self.assertEqual(dados["obras"]["15"]["slug"], "galpao-itu-15")
        self.assertEqual(fotos, [("15", "01.jpg")])
        self.assertIn("15", leitura["obras"])

    def test_obra_nova_incompleta_ou_sem_publicar_fica_fora(self):
        for texto in [None, INFO.replace("sim", "não"), INFO.replace("2026", ""), INFO.replace("em andamento", "talvez")]:
            leitura, dados, _, mudancas, avisos = self.com_obra("15", texto)
            self.assertEqual((dados, mudancas, len(avisos)), (self.dados, [], 1))
            self.assertNotIn("15", leitura["obras"])

    def test_fotos_trocadas(self):
        _, dados, fotos, _, avisos = self.com_obra("5", fotos={"01.jpg": "z", "02.jpg": "b"})
        self.assertEqual(dados["obras"]["5"], {"fotos": ["01.jpg", "02.jpg"]})
        self.assertEqual(len(fotos), 2)
        self.assertIn("capa mudou", avisos[0])

    def test_ocultar_e_trava_das_principais(self):
        _, dados, *_ = self.com_obra("5", INFO.replace("sim", "não"))
        self.assertTrue(dados["obras"]["5"]["oculta"])
        with self.assertRaises(s.Parar):
            self.com_obra("1", INFO.replace("sim", "não"))

    def test_principais(self):
        def com_ordem(ordem):
            return s.comparar(self.antes, {**copy.deepcopy(self.antes), "principais": ordem}, self.dados)
        self.assertEqual(com_ordem([5, 1, 2, 3])[1]["principais"], [5, 1, 2, 3])
        for ruim in [[1, 2, 3], [1, 2, 3, 99], [1, 1, 2, 3]]:
            _, dados, _, mudancas, avisos = com_ordem(ruim)
            self.assertEqual((dados["principais"], mudancas, len(avisos)), ([1, 2, 3, 4], [], 1))

    def test_sumico_em_massa_para_tudo(self):
        poucas = {"principais": [1, 2, 3, 4], "obras": {"1": obra(), "2": obra()}}
        with self.assertRaises(s.Parar):
            s.comparar(self.antes, poucas, self.dados)

    def test_listagem_ignora_subpasta_e_nome_estranho(self):
        def item(caminho, pasta=False):
            return {"Path": caminho, "IsDir": pasta, "Hashes": {"md5": "x"}}
        leitura, avisos, _ = s.montar_leitura([
            item("Projeto 11 X-", True), item("Projeto 11 X-/Retirar", True), item("Projeto 11 X-/Retirar/a.jpg"),
            item("Projeto 11 X-/P11 foto 10.JPG"), item("Projeto 11 X-/P11 foto 2.JPG"), item("Projeto 11 X-/c$.jpg"),
            item("Projeto 11 X-/b.heic"), item("4 obras principais", True),
            item("4 obras principais/2 - Projeto 14 Y", True), item("4 obras principais/1 - Projeto 11 X", True),
        ], lambda _: "")
        self.assertEqual(list(leitura["obras"]["11"]["fotos"]), ["P11 foto 2.JPG", "P11 foto 10.JPG"])
        self.assertEqual(leitura["principais"], [11, 14])
        self.assertEqual(len(avisos), 2)


if __name__ == "__main__":
    unittest.main()
