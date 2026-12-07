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
