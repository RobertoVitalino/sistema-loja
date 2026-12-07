from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from . import fiscal
from .models import Caixa, Cliente, MovimentoEstoque, OrdemServico, Produto, Venda


class Base(TestCase):
    def setUp(self):
        self.u = get_user_model().objects.create_user("g", password="x", is_staff=True)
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
