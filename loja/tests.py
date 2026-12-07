from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from . import fiscal
from .models import Caixa, Cliente, MovimentoEstoque, OrdemServico, Produto, Venda


class Base(TestCase):
    def setUp(self):
        from .models import SegundoFator
        self.u = get_user_model().objects.create_user("g", password="x", is_staff=True)
        SegundoFator.objects.create(usuario=self.u, segredo="JBSWY3DPEHPK3PXP", ativo=True)
        self.mouse = Produto.objects.create(codigo="1", nome="Mouse", custo=10, preco=Decimal("30.00"), estoque=5)
        self.serv = Produto.objects.create(codigo="S", nome="Formatação", servico=True, preco=100)


class VendaTests(Base):
    def test_venda_baixa_estoque_e_registra_movimento(self):
        v = Venda.registrar(vendedor=self.u, itens=[(self.mouse, 2, self.mouse.preco), (self.serv, 1, self.serv.preco)],
                            forma_pagamento="pix", desconto=Decimal("10"))
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 3)
        self.assertEqual(v.total, Decimal("150.00"))
        self.assertEqual(MovimentoEstoque.objects.filter(tipo="venda").count(), 1)

    def test_nao_vende_sem_estoque(self):
        with self.assertRaises(ValueError):
            Venda.registrar(vendedor=self.u, itens=[(self.mouse, 6, self.mouse.preco)], forma_pagamento="pix")
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 5)

    def test_cancelar_devolve_estoque(self):
        v = Venda.registrar(vendedor=self.u, itens=[(self.mouse, 2, self.mouse.preco)], forma_pagamento="dinheiro")
        v.cancelar(self.u)
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 5)
        self.assertEqual(v.status, Venda.CANCELADA)

    def test_fluxo_pdv_pela_tela(self):
        self.client.login(username="g", password="x")
        self.assertRedirects(self.client.get("/caixa/"), "/caixa/abrir/")
        self.client.post("/caixa/abrir/", {"valor_inicial": "50"})
        r = self.client.post("/caixa/finalizar/", {"itens": [{"id": self.mouse.pk, "q": 1}], "forma": "dinheiro",
                                                    "recebido": "50", "desconto": "0"}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        v = Venda.objects.get()
        self.assertEqual(v.troco, Decimal("20.00"))
        caixa = Caixa.objects.get()
        self.assertEqual(caixa.totais()["dinheiro_esperado"], Decimal("80.00"))
        for url in ["/", "/caixa/", "/vendas/", f"/vendas/{v.pk}/", "/produtos/", "/clientes/", "/os/",
                    "/relatorios/", "/estoque/historico/", "/caixa/fechar/", "/os/nova/", "/estoque/entrada/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


class OSTests(Base):
    def test_numeracao_e_status(self):
        c = Cliente.objects.create(nome="Ana")
        a = OrdemServico.objects.create(cliente=c, equipamento="PC", defeito="lento")
        b = OrdemServico.objects.create(cliente=c, equipamento="Note", defeito="tela")
        self.assertEqual((a.numero, b.numero), (1001, 1002))
        a.status = OrdemServico.ENTREGUE
        a.save()
        self.assertIsNotNone(a.entregue_em)
        self.client.login(username="g", password="x")
        self.assertEqual(self.client.get(f"/os/{a.pk}/imprimir/").status_code, 200)


@override_settings(FOCUS_NFE_TOKEN="tok", LOJA_CNPJ="12.345.678/0001-90")
class FiscalTests(Base):
    def test_payload_rateia_desconto(self):
        v = Venda.registrar(vendedor=self.u, itens=[(self.mouse, 1, self.mouse.preco), (self.serv, 1, self.serv.preco)],
                            forma_pagamento="credito", desconto=Decimal("13"), cpf_na_nota="123.456.789-09")
        d = fiscal.montar_nfce(v)
        self.assertEqual(d["cnpj_emitente"], "12345678000190")
        self.assertEqual(d["cpf_destinatario"], "12345678909")
        self.assertEqual(sum(Decimal(i.get("valor_desconto", "0")) for i in d["items"]), Decimal("13"))
        self.assertEqual(d["formas_pagamento"][0]["forma_pagamento"], "03")

    def test_cnpj_nao_emite_nfce(self):
        c = Cliente.objects.create(nome="Empresa", cpf_cnpj="12.345.678/0001-90")
        v = Venda.registrar(vendedor=self.u, itens=[(self.mouse, 1, self.mouse.preco)], forma_pagamento="pix", cliente=c)
        fiscal.emitir_nfce(v)
        self.assertEqual(v.nf_status, "erro")
        self.assertIn("NF-e", v.nf_mensagem)

    def test_autorizada(self):
        v = Venda.registrar(vendedor=self.u, itens=[(self.mouse, 1, self.mouse.preco)], forma_pagamento="pix")
        resp = mock.Mock(ok=True, content=b"x", json=lambda: {"status": "autorizado", "chave_nfe": "NFe123",
                                                              "caminho_danfe": "/arquivos/danfe.html"})
        with mock.patch("loja.fiscal.requests.post", return_value=resp):
            fiscal.emitir_nfce(v)
        self.assertEqual(v.nf_status, "autorizada")
        self.assertTrue(v.nf_url.endswith("/arquivos/danfe.html"))


from datetime import date  # noqa: E402

from django.utils import timezone  # noqa: E402

from .models import Atendimento, Contrato, Lancamento, Orcamento  # noqa: E402


class ServicosTests(Base):
    def setUp(self):
        super().setUp()
        self.cli = Cliente.objects.create(nome="Mercado", endereco="Av. 1")
        self.client.login(username="g", password="x")

    def test_serie_e_garantia_na_venda(self):
        self.mouse.controla_serie = True
        self.mouse.garantia_dias = 365
        self.mouse.save()
        self.client.post("/caixa/abrir/", {"valor_inicial": "0"})
        r = self.client.post("/caixa/finalizar/", {"itens": [{"id": self.mouse.pk, "q": 1}], "forma": "pix"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)  # sem série
        r = self.client.post("/caixa/finalizar/", {"itens": [{"id": self.mouse.pk, "q": 1, "serie": "ABC123"}],
                                                    "forma": "pix"}, content_type="application/json")
        self.assertEqual(r.status_code, 200, r.content)
        item = Venda.objects.get().itens.get()
        self.assertEqual(item.numero_serie, "ABC123")
        self.assertEqual((item.garantia_ate - timezone.localdate()).days, 365)
        self.assertContains(self.client.get("/garantia/?q=ABC123"), "ABC123")

    def test_troco_insuficiente_nao_grava_venda(self):
        self.client.post("/caixa/abrir/", {"valor_inicial": "0"})
        r = self.client.post("/caixa/finalizar/", {"itens": [{"id": self.mouse.pk, "q": 1}], "forma": "dinheiro",
                                                    "recebido": "5"}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Venda.objects.exists())
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 5)

    def test_orcamento_vira_servico_com_materiais(self):
        data = {"cliente": self.cli.pk, "titulo": "4 câmeras", "status": "aberto", "desconto": "0",
                "condicoes": "", "validade": "",
                "itens-TOTAL_FORMS": "2", "itens-INITIAL_FORMS": "0", "itens-MIN_NUM_FORMS": "0",
                "itens-MAX_NUM_FORMS": "1000",
                "itens-0-produto": self.mouse.pk, "itens-0-quantidade": "2", "itens-0-descricao": "",
                "itens-0-preco_unitario": "",
                "itens-1-produto": "", "itens-1-descricao": "Mão de obra", "itens-1-quantidade": "1",
                "itens-1-preco_unitario": "200"}
        r = self.client.post("/orcamentos/novo/", data)
        o = Orcamento.objects.get()
        self.assertEqual(o.total, Decimal("260.00"))
        self.assertEqual(self.client.get(f"/orcamentos/{o.pk}/imprimir/").status_code, 200)
        r = self.client.post(f"/orcamentos/{o.pk}/converter/", {"destino": "servico"})
        a = Atendimento.objects.get()
        self.assertRedirects(r, f"/servicos/{a.pk}/")
        self.assertEqual(a.valor_servico, Decimal("200"))
        self.assertEqual(a.materiais.get().quantidade, 2)
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 3)
        # concluir gera conta a receber
        self.client.post(f"/servicos/{a.pk}/status/", {"status": "concluido"})
        lanc = Lancamento.objects.get(atendimento=a)
        self.assertEqual(lanc.valor, Decimal("260.00"))
        # devolver material
        m = a.materiais.get()
        self.client.post(f"/servicos/{a.pk}/material/", {"remover": m.pk})
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 5)

    def test_orcamento_vai_ao_caixa_com_preco_do_orcamento(self):
        o = Orcamento.objects.create(cliente=self.cli, titulo="Mouse")
        o.itens.create(produto=self.mouse, quantidade=1, preco_unitario=Decimal("25"))
        self.client.post("/caixa/abrir/", {"valor_inicial": "0"})
        self.assertContains(self.client.get(f"/caixa/?orcamento={o.pk}"), "do orçamento")
        self.client.post("/caixa/finalizar/", {"orcamento": o.pk, "itens": [{"id": self.mouse.pk, "q": 1}],
                                               "forma": "pix"}, content_type="application/json")
        self.assertEqual(Venda.objects.get().total, Decimal("25.00"))
        o.refresh_from_db()
        self.assertEqual(o.status, Orcamento.CONVERTIDO)

    def test_peca_na_os(self):
        o = OrdemServico.objects.create(cliente=self.cli, equipamento="PC", defeito="x", valor_servico=50)
        self.client.post(f"/os/{o.pk}/peca/", {"produto": self.mouse.pk, "quantidade": 1})
        o.refresh_from_db()
        self.assertEqual(o.valor_pecas, Decimal("30.00"))
        self.mouse.refresh_from_db()
        self.assertEqual(self.mouse.estoque, 4)
        o.status = OrdemServico.ENTREGUE
        o.save()
        self.assertEqual(Lancamento.objects.get(os=o).valor, Decimal("80.00"))

    def test_mensalidades_sem_duplicar(self):
        Contrato.objects.create(cliente=self.cli, descricao="Suporte", valor_mensal=300, dia_vencimento=31,
                                inicio=date(2026, 1, 1))
        self.assertEqual(Contrato.gerar_mensalidades(2026, 2), 1)
        self.assertEqual(Contrato.gerar_mensalidades(2026, 2), 0)
        self.assertEqual(Lancamento.objects.get().vencimento, date(2026, 2, 28))

    def test_telas_abrem(self):
        a = Atendimento.objects.create(cliente=self.cli, agendado_para=timezone.now(), descricao="x")
        c = Contrato.objects.create(cliente=self.cli, descricao="S", valor_mensal=1)
        for url in ["/orcamentos/", "/orcamentos/novo/", "/servicos/", "/servicos/agenda/", "/servicos/novo/",
                    f"/servicos/{a.pk}/", f"/servicos/{a.pk}/imprimir/", "/contratos/", f"/contratos/{c.pk}/",
                    "/financeiro/", "/financeiro/novo/", "/fornecedores/", "/fornecedores/novo/", "/garantia/?q=Mer",
                    "/relatorios/", "/", f"/clientes/{self.cli.pk}/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)


from pathlib import Path  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402

from . import notas  # noqa: E402
from .models import (Configuracao, Fornecedor, ItemNotaEntrada, MargemCategoria, NotaEntrada,  # noqa: E402
                     ProdutoFornecedor, preco_sugerido)

XML = (Path(__file__).parent / "fixtures_teste" / "nfe_exemplo.xml").read_bytes()


@override_settings(LOJA_CNPJ="68.575.105/0001-02")
class NotaEntradaTests(Base):
    def setUp(self):
        super().setUp()
        self.mouse.ean = "7891000000011"
        self.mouse.categoria = "Periféricos"
        self.mouse.save()
        self.client.login(username="g", password="x")

    def test_chave(self):
        self.assertTrue(notas.chave_valida("50251200000000000100550010000012341000123450"))
        self.assertFalse(notas.chave_valida("50251200000000000100550010000012341000123451"))

    def test_preco_sugerido(self):
        self.assertEqual(preco_sugerido(Decimal("65"), 35, arredondar=False), Decimal("100.00"))
        self.assertEqual(preco_sugerido(Decimal("65"), 35, arredondar=True), Decimal("100.90"))
        self.assertEqual(preco_sugerido(Decimal("12.36"), 40, arredondar=True), Decimal("20.90"))

    def test_importa_confere_e_lanca(self):
        r = self.client.post("/notas/importar/", {"xml": SimpleUploadedFile("nota.xml", XML, "text/xml")})
        nota = NotaEntrada.objects.get()
        self.assertRedirects(r, f"/notas/{nota.pk}/")
        self.assertEqual(nota.fornecedor.cnpj, "11.222.333/0001-44")
        self.assertEqual(nota.aviso, "")
        i1, i2 = nota.itens.all()
        # item 1 reconhecido pelo EAN; frete/IPI/ST do item + rateio do frete do cabeçalho
        self.assertEqual((i1.acao, i1.produto), (ItemNotaEntrada.VINCULAR, self.mouse))
        self.assertEqual(i1.custo_total, Decimal("123.55"))
        self.assertEqual(i1.custo_unitario, Decimal("12.36"))
        self.assertEqual(i2.acao, ItemNotaEntrada.NOVO)
        self.assertEqual(self.client.get(f"/notas/{nota.pk}/").status_code, 200)
        # conferência: caixa com 10 cabos, preço digitado no mouse
        self.client.post(f"/notas/{nota.pk}/", {
            f"i{i1.pk}-acao": "vincular", f"i{i1.pk}-produto": self.mouse.pk, f"i{i1.pk}-fator": "1",
            f"i{i1.pk}-categoria": "Periféricos", f"i{i1.pk}-preco": "24.90",
            f"i{i2.pk}-acao": "novo", f"i{i2.pk}-produto": "", f"i{i2.pk}-fator": "10",
            f"i{i2.pk}-categoria": "Cabos", f"i{i2.pk}-preco": "", "lancar": "1"})
        nota.refresh_from_db()
        self.assertEqual(nota.status, NotaEntrada.LANCADA)
        self.mouse.refresh_from_db()
        self.assertEqual((self.mouse.estoque, self.mouse.custo, self.mouse.preco), (15, Decimal("12.36"), Decimal("24.90")))
        cabo = Produto.objects.get(nome__startswith="CABO HDMI")
        self.assertEqual((cabo.estoque, cabo.custo, cabo.categoria), (20, Decimal("10.32"), "Cabos"))
        self.assertGreater(cabo.preco, cabo.custo)
        self.assertEqual(ProdutoFornecedor.objects.get(codigo="CB-55").fator, 10)
        pagar = Lancamento.objects.filter(tipo="pagar").order_by("vencimento")
        self.assertEqual([(p.valor, p.vencimento) for p in pagar],
                         [(Decimal("165.00"), date(2027, 1, 4)), (Decimal("165.00"), date(2027, 2, 3))])
        # mesma nota de novo é recusada
        r = self.client.post("/notas/importar/", {"xml": SimpleUploadedFile("nota.xml", XML, "text/xml")}, follow=True)
        self.assertContains(r, "já foi importada")

    def test_proxima_nota_reconhece_codigo_do_fornecedor(self):
        f = Fornecedor.objects.create(nome="Distri", cnpj="11.222.333/0001-44")
        cabo = Produto.objects.create(codigo="CAB", nome="Cabo HDMI 3m", preco=30, categoria="Cabos")
        ProdutoFornecedor.objects.create(fornecedor=f, codigo="CB-55", produto=cabo, fator=10)
        MargemCategoria.objects.create(categoria="Cabos", margem=60)
        nota = notas.criar_nota(notas.ler_xml(XML), self.u)
        i2 = nota.itens.get(n_item=2)
        self.assertEqual((i2.produto, i2.fator, i2.quantidade_estoque), (cabo, 10, 20))
        self.assertEqual(nota.fornecedor, f)
        # 60% de margem da categoria: 10.32 / 0.4 = 25.80 -> 25.90
        self.assertEqual(i2.preco_venda, Decimal("25.90"))

    @override_settings(LOJA_CNPJ="99.999.999/0001-99")
    def test_avisa_cnpj_diferente(self):
        nota = notas.criar_nota(notas.ler_xml(XML), self.u)
        self.assertIn("outro CNPJ", nota.aviso)

    def test_xml_invalido(self):
        with self.assertRaises(notas.ErroNota):
            notas.ler_xml(b"<html>nada</html>")
        bomba = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><x>&b;</x>'
        with self.assertRaises(notas.ErroNota):
            notas.ler_xml(bomba)

    def test_chave_sem_emissor(self):
        r = self.client.post("/notas/importar/", {"chave": "5025 1200 0000 0000 0100 5500 1000 0012 3410 0012 3450"},
                             follow=True)
        self.assertContains(r, "importe o arquivo XML")

    @override_settings(FOCUS_NFE_TOKEN="tok")
    def test_chave_baixa_pela_focus(self):
        ok = mock.Mock(status_code=200, text=XML.decode(), content=XML)
        with mock.patch("loja.notas.requests.get", return_value=ok) as g:
            nota = notas.baixar_pela_chave("50251200000000000100550010000012341000123450", self.u)
        self.assertIn("/v2/nfes_recebidas/50251200000000000100550010000012341000123450.xml", g.call_args[0][0])
        self.assertEqual(nota.origem, "chave")

    def test_tela_precos(self):
        Configuracao.atual()
        self.assertEqual(self.client.get("/precos/").status_code, 200)
        self.assertEqual(self.client.get("/notas/").status_code, 200)
        self.assertEqual(self.client.get("/notas/importar/").status_code, 200)



import pyotp  # noqa: E402
from django.contrib.auth.models import Group  # noqa: E402

from .models import Auditoria, SegundoFator, TentativaLogin  # noqa: E402


class SegurancaTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.vend = User.objects.create_user("vend", password="Senha-forte-123")
        self.vend.groups.add(Group.objects.get_or_create(name="Vendedor")[0])
        self.tec = User.objects.create_user("tec", password="Senha-forte-123")
        self.tec.groups.add(Group.objects.get_or_create(name="Técnico")[0])
        self.ger = User.objects.create_user("ger", password="Senha-forte-123", is_staff=True)

    def _entrar(self, u, senha="Senha-forte-123", **extra):
        return self.client.post("/entrar/", {"username": u, "password": senha}, **extra)

    def test_bloqueio_apos_5_erros(self):
        for _ in range(5):
            self._entrar("vend", "errada")
        r = self._entrar("vend")  # senha certa, mas bloqueado
        self.assertContains(r, "bloqueado")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(Auditoria.objects.filter(acao="login_bloqueado").exists())

    def test_perfis(self):
        self.client.force_login(self.vend)
        self.assertEqual(self.client.get("/caixa/abrir/").status_code, 200)
        for url in ["/financeiro/", "/relatorios/", "/notas/importar/", "/produtos/novo/", "/auditoria/",
                    "/fornecedores/", "/admin/"]:
            self.assertIn(self.client.get(url).status_code, (403, 302), url)
        self.assertEqual(self.client.get("/financeiro/").status_code, 403)
        self.client.force_login(self.tec)
        self.assertEqual(self.client.get("/servicos/agenda/").status_code, 200)
        self.assertEqual(self.client.get("/caixa/").status_code, 403)
        self.assertTrue(Auditoria.objects.filter(acao="acesso_negado").exists())

    def test_menu_esconde_telas_sem_permissao(self):
        self.client.force_login(self.vend)
        r = self.client.get("/")
        self.assertNotContains(r, ">Financeiro<")
        self.assertContains(r, ">Caixa<")

    def test_gerente_obrigado_a_ativar_2fa(self):
        self.client.force_login(self.ger)
        self.assertRedirects(self.client.get("/financeiro/"), "/seguranca/duas-etapas/")
        r = self.client.get("/seguranca/duas-etapas/")
        self.assertContains(r, "data:image/svg+xml")
        sf = SegundoFator.objects.get(usuario=self.ger)
        r = self.client.post("/seguranca/duas-etapas/", {"codigo": pyotp.TOTP(sf.segredo).now()})
        self.assertContains(r, "códigos de emergência")
        self.assertEqual(self.client.get("/financeiro/").status_code, 200)

    def test_login_com_2fa(self):
        sf = SegundoFator.objects.create(usuario=self.ger, segredo=pyotp.random_base32(), ativo=True)
        r = self._entrar("ger")
        self.assertRedirects(r, "/entrar/codigo/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(self.client.post("/entrar/codigo/", {"codigo": "000000"}), "incorreto")
        codigo = pyotp.TOTP(sf.segredo).now()
        self.assertRedirects(self.client.post("/entrar/codigo/", {"codigo": codigo}), "/")
        self.assertIn("_auth_user_id", self.client.session)
        # o mesmo código não serve duas vezes
        self.client.logout()
        self._entrar("ger")
        self.assertContains(self.client.post("/entrar/codigo/", {"codigo": codigo}), "incorreto")

    def test_codigo_de_emergencia(self):
        from django.contrib.auth.hashers import make_password
        SegundoFator.objects.create(usuario=self.ger, segredo=pyotp.random_base32(), ativo=True,
                                    codigos_reserva=[make_password("ABCD1234")])
        self._entrar("ger")
        self.assertRedirects(self.client.post("/entrar/codigo/", {"codigo": "abcd1234"}), "/")
        self.assertEqual(SegundoFator.objects.get(usuario=self.ger).codigos_reserva, [])

    def test_redirecionamento_externo_bloqueado(self):
        r = self.client.post("/entrar/?next=https://site-malicioso.com/", {"username": "vend",
                                                                           "password": "Senha-forte-123",
                                                                           "next": "https://site-malicioso.com/"})
        self.assertRedirects(r, "/")

    def test_cabecalhos_de_seguranca(self):
        r = self.client.get("/entrar/")
        self.assertIn("frame-ancestors 'none'", r["Content-Security-Policy"])
        self.assertEqual(r["X-Frame-Options"], "DENY")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")

    def test_senha_fraca_recusada(self):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError
        for fraca in ["123456789", "senha", "loja1234"]:
            with self.assertRaises(ValidationError):
                validate_password(fraca)

    def test_auditoria_nao_pode_ser_apagada(self):
        a = Auditoria.objects.create(acao="teste")
        with self.assertRaises(ValueError):
            a.delete()
        with self.assertRaises(ValueError):
            a.save()

    def test_auditoria_registra_preco_e_venda(self):
        p = Produto.objects.create(codigo="X", nome="Mouse", preco=10, custo=5, estoque=3)
        p.preco = 12
        p.save()
        self.assertTrue(Auditoria.objects.filter(acao="produto_alterado", detalhe__contains="10").exists())
        Venda.registrar(vendedor=self.vend, itens=[(p, 1, p.preco)], forma_pagamento="pix", desconto=2)
        self.assertTrue(Auditoria.objects.filter(acao="venda", detalhe__contains="desconto").exists())

    def test_backup(self):
        SegundoFator.objects.create(usuario=self.ger, segredo=pyotp.random_base32(), ativo=True)
        self.client.force_login(self.ger)
        r = self.client.post("/auditoria/backup/")
        self.assertEqual(r["Content-Type"], "application/gzip")
        self.assertTrue(Auditoria.objects.filter(acao="backup_baixado").exists())
        self.client.force_login(self.vend)
        self.assertEqual(self.client.post("/auditoria/backup/").status_code, 403)


class FormatoReaisTest(TestCase):
    def test_brl(self):
        from loja.templatetags.loja_tags import brl
        self.assertEqual(brl(Decimal("2149.9")), "2.149,90")
        self.assertEqual(brl(Decimal("1234567.005")), "1.234.567,01")
        self.assertEqual(brl(0), "0,00")
        self.assertEqual(brl(Decimal("-15.5")), "-15,50")
