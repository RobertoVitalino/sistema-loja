from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import F, Sum
from django.utils import timezone

D0 = Decimal("0")


class Produto(models.Model):
    codigo = models.CharField("código / código de barras", max_length=60, unique=True)
    nome = models.CharField(max_length=200)
    categoria = models.CharField(max_length=80, blank=True)
    servico = models.BooleanField("é serviço (sem estoque)", default=False)
    custo = models.DecimalField("preço de custo", max_digits=10, decimal_places=2, default=D0)
    preco = models.DecimalField("preço de venda", max_digits=10, decimal_places=2)
    estoque = models.IntegerField(default=0)
    estoque_minimo = models.IntegerField("estoque mínimo", default=0)
    garantia_dias = models.PositiveIntegerField("garantia (dias)", default=90)
    # Dados fiscais (o contador informa)
    ncm = models.CharField("NCM", max_length=8, blank=True)
    cfop = models.CharField("CFOP", max_length=4, default="5102")
    unidade = models.CharField(max_length=6, default="UN")
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome

    @property
    def estoque_baixo(self):
        return not self.servico and self.estoque <= self.estoque_minimo

    @property
    def margem(self):
        if not self.preco:
            return None
        return round((self.preco - self.custo) / self.preco * 100)


class Cliente(models.Model):
    nome = models.CharField(max_length=200)
    telefone = models.CharField("telefone / WhatsApp", max_length=30, blank=True)
    cpf_cnpj = models.CharField("CPF ou CNPJ", max_length=20, blank=True)
    email = models.EmailField(blank=True)
    endereco = models.CharField("endereço", max_length=250, blank=True)
    observacoes = models.TextField("observações", blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nome"]

    def __str__(self):
        return self.nome


class MovimentoEstoque(models.Model):
    ENTRADA, VENDA, ESTORNO, AJUSTE, OS = "entrada", "venda", "estorno", "ajuste", "os"
    TIPOS = [(ENTRADA, "Entrada de mercadoria"), (VENDA, "Venda"), (ESTORNO, "Cancelamento de venda"),
             (AJUSTE, "Ajuste/inventário"), (OS, "Peça usada em OS")]
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name="movimentos")
    tipo = models.CharField(max_length=10, choices=TIPOS)
    quantidade = models.IntegerField(help_text="positivo entra, negativo sai")
    custo_unitario = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    observacao = models.CharField("observação", max_length=200, blank=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    data = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-data"]
        verbose_name = "movimento de estoque"
        verbose_name_plural = "movimentos de estoque"


def mover_estoque(produto, quantidade, tipo, usuario=None, observacao="", custo=None):
    """Altera o estoque de forma atômica e registra o histórico."""
    if produto.servico or quantidade == 0:
        return
    Produto.objects.filter(pk=produto.pk).update(estoque=F("estoque") + quantidade)
    MovimentoEstoque.objects.create(produto=produto, tipo=tipo, quantidade=quantidade,
                                    custo_unitario=custo, usuario=usuario, observacao=observacao)
    produto.refresh_from_db(fields=["estoque"])


class Caixa(models.Model):
    """Abertura e fechamento de caixa por operador (cada computador/funcionário)."""
    operador = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    aberto_em = models.DateTimeField(default=timezone.now)
    valor_inicial = models.DecimalField("troco inicial", max_digits=10, decimal_places=2, default=D0)
    fechado_em = models.DateTimeField(null=True, blank=True)
    valor_contado = models.DecimalField("dinheiro contado no fechamento", max_digits=10,
                                        decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["-aberto_em"]

    def __str__(self):
        return f"Caixa de {self.operador} em {timezone.localtime(self.aberto_em):%d/%m %H:%M}"

    @classmethod
    def aberto_de(cls, user):
        return cls.objects.filter(operador=user, fechado_em__isnull=True).first()

    def totais(self):
        vendas = self.vendas.filter(status=Venda.FINALIZADA)
        por_forma = {f: D0 for f, _ in Venda.FORMAS}
        for v in vendas.values("forma_pagamento").annotate(t=Sum("total")):
            por_forma[v["forma_pagamento"]] = v["t"]
        esperado = self.valor_inicial + por_forma.get(Venda.DINHEIRO, D0)
        return {"por_forma": por_forma, "dinheiro_esperado": esperado,
                "total": sum(por_forma.values(), D0), "quantidade": vendas.count()}


class Venda(models.Model):
    DINHEIRO, PIX, DEBITO, CREDITO = "dinheiro", "pix", "debito", "credito"
    FORMAS = [(DINHEIRO, "Dinheiro"), (PIX, "Pix"), (DEBITO, "Cartão de débito"), (CREDITO, "Cartão de crédito")]
    FINALIZADA, CANCELADA = "finalizada", "cancelada"
    STATUS = [(FINALIZADA, "Finalizada"), (CANCELADA, "Cancelada")]
    NF_STATUS = [("nao_emitida", "Não emitida"), ("processando", "Processando"), ("autorizada", "Autorizada"),
                 ("erro", "Erro"), ("cancelada", "Cancelada")]

    data = models.DateTimeField(default=timezone.now)
    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True, blank=True, related_name="vendas")
    cpf_na_nota = models.CharField("CPF na nota", max_length=20, blank=True)
    vendedor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    caixa = models.ForeignKey(Caixa, on_delete=models.PROTECT, null=True, blank=True, related_name="vendas")
    forma_pagamento = models.CharField(max_length=10, choices=FORMAS)
    parcelas = models.PositiveSmallIntegerField(default=1)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=D0)
    desconto = models.DecimalField(max_digits=10, decimal_places=2, default=D0)
    total = models.DecimalField(max_digits=10, decimal_places=2, default=D0)
    valor_recebido = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=FINALIZADA)
    nf_status = models.CharField("nota fiscal", max_length=12, choices=NF_STATUS, default="nao_emitida")
    nf_chave = models.CharField(max_length=60, blank=True)
    nf_url = models.URLField("link do DANFE", max_length=500, blank=True)
    nf_mensagem = models.TextField(blank=True)

    class Meta:
        ordering = ["-data"]

    def __str__(self):
        return f"Venda {self.pk}"

    @property
    def troco(self):
        if self.valor_recebido is None:
            return None
        return max(self.valor_recebido - self.total, D0)

    @property
    def custo_total(self):
        return sum((i.custo_unitario * i.quantidade for i in self.itens.all()), D0)

    @classmethod
    @transaction.atomic
    def registrar(cls, *, vendedor, itens, forma_pagamento, desconto=D0, cliente=None,
                  cpf_na_nota="", valor_recebido=None, parcelas=1, caixa=None):
        """itens: lista de (produto, quantidade, preço unitário). Valida estoque e dá baixa."""
        if not itens:
            raise ValueError("A venda não tem itens.")
        produtos = {p.pk: p for p in Produto.objects.select_for_update().filter(pk__in=[p.pk for p, _, _ in itens])}
        subtotal = D0
        for produto, qtd, preco in itens:
            p = produtos[produto.pk]
            if qtd <= 0:
                raise ValueError(f"Quantidade inválida para {p.nome}.")
            if not p.servico and qtd > p.estoque:
                raise ValueError(f"Estoque insuficiente de {p.nome} (há {p.estoque}).")
            subtotal += preco * qtd
        desconto = Decimal(desconto or 0)
        if desconto < 0 or desconto > subtotal:
            raise ValueError("Desconto inválido.")
        venda = cls.objects.create(vendedor=vendedor, cliente=cliente, cpf_na_nota=cpf_na_nota,
                                   forma_pagamento=forma_pagamento, parcelas=parcelas, caixa=caixa,
                                   subtotal=subtotal, desconto=desconto, total=subtotal - desconto,
                                   valor_recebido=valor_recebido)
        for produto, qtd, preco in itens:
            p = produtos[produto.pk]
            ItemVenda.objects.create(venda=venda, produto=p, descricao=p.nome, quantidade=qtd,
                                     preco_unitario=preco, custo_unitario=p.custo)
            mover_estoque(p, -qtd, MovimentoEstoque.VENDA, vendedor, f"Venda {venda.pk}")
        return venda

    @transaction.atomic
    def cancelar(self, usuario):
        if self.status == self.CANCELADA:
            return
        for item in self.itens.select_related("produto"):
            mover_estoque(item.produto, item.quantidade, MovimentoEstoque.ESTORNO, usuario, f"Venda {self.pk} cancelada")
        self.status = self.CANCELADA
        self.save(update_fields=["status"])


class ItemVenda(models.Model):
    venda = models.ForeignKey(Venda, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    descricao = models.CharField(max_length=200)
    quantidade = models.PositiveIntegerField()
    preco_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    custo_unitario = models.DecimalField(max_digits=10, decimal_places=2, default=D0)

    @property
    def total(self):
        return self.preco_unitario * self.quantidade


class OrdemServico(models.Model):
    ABERTA, ORCAMENTO, APROVADA, REPARO, PRONTA, ENTREGUE, RECUSADA = (
        "aberta", "orcamento", "aprovada", "reparo", "pronta", "entregue", "recusada")
    STATUS = [(ABERTA, "Aberta"), (ORCAMENTO, "Aguardando aprovação"), (APROVADA, "Aprovada"),
              (REPARO, "Em reparo"), (PRONTA, "Pronta"), (ENTREGUE, "Entregue"), (RECUSADA, "Orçamento recusado")]
    PROXIMO = {ABERTA: ORCAMENTO, ORCAMENTO: APROVADA, APROVADA: REPARO, REPARO: PRONTA, PRONTA: ENTREGUE}

    numero = models.PositiveIntegerField("nº", unique=True, editable=False)
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="ordens")
    equipamento = models.CharField(max_length=120, help_text="Ex.: notebook, PC, impressora")
    marca_modelo = models.CharField("marca e modelo", max_length=120, blank=True)
    numero_serie = models.CharField("nº de série", max_length=80, blank=True)
    senha_equipamento = models.CharField("senha do equipamento", max_length=60, blank=True)
    acessorios = models.CharField("acessórios deixados", max_length=200, blank=True,
                                  help_text="Ex.: carregador, bolsa")
    defeito = models.TextField("defeito relatado pelo cliente")
    diagnostico = models.TextField("diagnóstico / serviço feito", blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=ABERTA)
    tecnico = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                verbose_name="técnico")
    valor_servico = models.DecimalField("mão de obra", max_digits=10, decimal_places=2, default=D0)
    valor_pecas = models.DecimalField("peças", max_digits=10, decimal_places=2, default=D0)
    entrada = models.DateTimeField(default=timezone.now)
    previsao = models.DateField("previsão de entrega", null=True, blank=True)
    entregue_em = models.DateTimeField(null=True, blank=True)
    garantia_dias = models.PositiveIntegerField("garantia (dias)", default=90)
    forma_pagamento = models.CharField(max_length=10, choices=Venda.FORMAS, blank=True)

    class Meta:
        ordering = ["-numero"]
        verbose_name = "ordem de serviço"
        verbose_name_plural = "ordens de serviço"

    def __str__(self):
        return f"OS {self.numero}"

    @property
    def total(self):
        return self.valor_servico + self.valor_pecas

    @property
    def proximo_status(self):
        return self.PROXIMO.get(self.status)

    def save(self, *args, **kwargs):
        if not self.numero:
            with transaction.atomic():
                ultimo = OrdemServico.objects.select_for_update().aggregate(m=models.Max("numero"))["m"]
                self.numero = (ultimo or 1000) + 1
                return super().save(*args, **kwargs)
        if self.status == self.ENTREGUE and not self.entregue_em:
            self.entregue_em = timezone.now()
        return super().save(*args, **kwargs)
