from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models, transaction
from django.db.models import F, Sum
from django.utils import timezone

D0 = Decimal("0")


class Produto(models.Model):
    codigo = models.CharField("código / código de barras", max_length=60, unique=True)
    ean = models.CharField("código de barras (EAN/GTIN)", max_length=14, blank=True, db_index=True)
    nome = models.CharField(max_length=200)
    categoria = models.CharField(max_length=80, blank=True)
    servico = models.BooleanField("é serviço (sem estoque)", default=False)
    custo = models.DecimalField("preço de custo", max_digits=10, decimal_places=2, default=D0)
    preco = models.DecimalField("preço de venda", max_digits=10, decimal_places=2)
    estoque = models.IntegerField(default=0)
    estoque_minimo = models.IntegerField("estoque mínimo", default=0)
    garantia_dias = models.PositiveIntegerField("garantia (dias)", default=90)
    controla_serie = models.BooleanField("pedir nº de série na venda", default=False)
    fornecedor = models.ForeignKey("Fornecedor", on_delete=models.SET_NULL, null=True, blank=True)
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
        """itens: lista de (produto, quantidade, preço unitário[, nº de série]). Valida estoque e dá baixa."""
        itens = [tuple(i) + ("",) * (4 - len(i)) for i in itens]
        if not itens:
            raise ValueError("A venda não tem itens.")
        produtos = {p.pk: p for p in Produto.objects.select_for_update().filter(pk__in=[i[0].pk for i in itens])}
        subtotal = D0
        for produto, qtd, preco, _ in itens:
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
        hoje = timezone.localdate()
        for produto, qtd, preco, serie in itens:
            p = produtos[produto.pk]
            ItemVenda.objects.create(venda=venda, produto=p, descricao=p.nome, quantidade=qtd,
                                     preco_unitario=preco, custo_unitario=p.custo, numero_serie=serie or "",
                                     garantia_ate=hoje + timedelta(days=p.garantia_dias) if p.garantia_dias else None)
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
    numero_serie = models.CharField("nº de série", max_length=200, blank=True)
    garantia_ate = models.DateField(null=True, blank=True)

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
            super().save(*args, **kwargs)
            Lancamento.gerar_recebimento(self.total, f"OS {self.numero}", self.cliente, os=self,
                                         forma=self.forma_pagamento)
            return
        return super().save(*args, **kwargs)

    def recalcular_pecas(self):
        self.valor_pecas = sum((p.total for p in self.pecas.all()), D0)
        OrdemServico.objects.filter(pk=self.pk).update(valor_pecas=self.valor_pecas)


class PecaOS(models.Model):
    """Peça do estoque usada numa OS (dá baixa no estoque)."""
    os = models.ForeignKey(OrdemServico, on_delete=models.CASCADE, related_name="pecas")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade = models.PositiveIntegerField(default=1)
    preco_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    numero_serie = models.CharField("nº de série", max_length=120, blank=True)

    @property
    def total(self):
        return self.preco_unitario * self.quantidade


class Fornecedor(models.Model):
    nome = models.CharField(max_length=200)
    cnpj = models.CharField("CNPJ/CPF", max_length=20, blank=True)
    contato = models.CharField("pessoa de contato", max_length=100, blank=True)
    telefone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    site = models.CharField(max_length=200, blank=True)
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["nome"]
        verbose_name_plural = "fornecedores"

    def __str__(self):
        return self.nome


class Orcamento(models.Model):
    ABERTO, APROVADO, RECUSADO, CONVERTIDO = "aberto", "aprovado", "recusado", "convertido"
    STATUS = [(ABERTO, "Aguardando cliente"), (APROVADO, "Aprovado"), (RECUSADO, "Recusado"),
              (CONVERTIDO, "Convertido em venda/serviço")]
    numero = models.PositiveIntegerField("nº", unique=True, editable=False)
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="orcamentos")
    titulo = models.CharField("título", max_length=150, help_text="Ex.: Instalação de 4 câmeras")
    data = models.DateTimeField(default=timezone.now)
    validade = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=ABERTO)
    desconto = models.DecimalField(max_digits=10, decimal_places=2, default=D0)
    condicoes = models.TextField("condições / observações", blank=True,
                                 default="Pagamento: 50% na aprovação e 50% na conclusão. Garantia de 90 dias.")
    vendedor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ["-numero"]
        verbose_name = "orçamento"

    def __str__(self):
        return f"Orçamento {self.numero}"

    @property
    def subtotal(self):
        return sum((i.total for i in self.itens.all()), D0)

    @property
    def total(self):
        return self.subtotal - self.desconto

    def save(self, *args, **kwargs):
        if not self.numero:
            ultimo = Orcamento.objects.aggregate(m=models.Max("numero"))["m"]
            self.numero = (ultimo or 0) + 1
            if not self.validade:
                self.validade = timezone.localdate() + timedelta(days=10)
        return super().save(*args, **kwargs)


class ItemOrcamento(models.Model):
    orcamento = models.ForeignKey(Orcamento, on_delete=models.CASCADE, related_name="itens")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, null=True, blank=True,
                                help_text="Deixe vazio para mão de obra ou item avulso")
    descricao = models.CharField("descrição", max_length=200, blank=True)
    quantidade = models.DecimalField(max_digits=8, decimal_places=2, default=1)
    preco_unitario = models.DecimalField("preço unitário", max_digits=10, decimal_places=2, null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.produto and not self.descricao:
            self.descricao = self.produto.nome
        if self.produto and self.preco_unitario is None:
            self.preco_unitario = self.produto.preco
        self.preco_unitario = self.preco_unitario or D0
        return super().save(*args, **kwargs)

    @property
    def total(self):
        return (self.preco_unitario or D0) * self.quantidade


class Contrato(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="contratos")
    descricao = models.CharField("descrição", max_length=200,
                                 help_text="Ex.: Suporte mensal a 10 computadores e monitoramento de câmeras")
    valor_mensal = models.DecimalField("valor mensal", max_digits=10, decimal_places=2)
    dia_vencimento = models.PositiveSmallIntegerField("dia de vencimento", default=10)
    visitas_mes = models.PositiveSmallIntegerField("visitas incluídas por mês", default=1)
    inicio = models.DateField("início", default=timezone.localdate)
    fim = models.DateField(null=True, blank=True)
    ativo = models.BooleanField(default=True)
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["cliente__nome"]

    def __str__(self):
        return f"{self.cliente} · {self.descricao}"

    def visitas_no_mes(self, ano, mes):
        return self.atendimentos.filter(agendado_para__year=ano, agendado_para__month=mes).exclude(
            status=Atendimento.CANCELADO).count()

    @classmethod
    def gerar_mensalidades(cls, ano, mes):
        """Cria as contas a receber do mês para os contratos ativos (não duplica)."""
        import calendar
        from datetime import date
        criadas = 0
        ultimo_dia = calendar.monthrange(ano, mes)[1]
        for c in cls.objects.filter(ativo=True, inicio__lte=date(ano, mes, ultimo_dia)):
            if c.fim and c.fim < date(ano, mes, 1):
                continue
            ref = f"{mes:02d}/{ano}"
            if Lancamento.objects.filter(contrato=c, competencia=ref).exists():
                continue
            Lancamento.objects.create(tipo=Lancamento.RECEBER, descricao=f"Mensalidade {ref} · {c.descricao}",
                                      categoria="Contratos", cliente=c.cliente, contrato=c, competencia=ref,
                                      valor=c.valor_mensal, vencimento=date(ano, mes, min(c.dia_vencimento, ultimo_dia)))
            criadas += 1
        return criadas


class Atendimento(models.Model):
    """Serviço em campo: instalação de câmeras, rede, manutenção no cliente etc."""
    TIPOS = [("cameras", "Instalação de câmeras / CFTV"), ("rede", "Rede e cabeamento"),
             ("manutencao", "Manutenção / suporte no local"), ("alarme", "Alarme e cerca elétrica"),
             ("instalacao", "Instalação de equipamentos"), ("outro", "Outro")]
    AGENDADO, EXECUCAO, CONCLUIDO, CANCELADO = "agendado", "execucao", "concluido", "cancelado"
    STATUS = [(AGENDADO, "Agendado"), (EXECUCAO, "Em execução"), (CONCLUIDO, "Concluído"), (CANCELADO, "Cancelado")]
    numero = models.PositiveIntegerField("nº", unique=True, editable=False)
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="atendimentos")
    tipo = models.CharField(max_length=12, choices=TIPOS, default="cameras")
    endereco = models.CharField("endereço do serviço", max_length=250, blank=True)
    contato_local = models.CharField("contato no local", max_length=120, blank=True)
    agendado_para = models.DateTimeField("data e hora")
    duracao_horas = models.DecimalField("duração prevista (h)", max_digits=4, decimal_places=1, default=2)
    tecnicos = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="atendimentos",
                                      verbose_name="técnicos")
    descricao = models.TextField("o que deve ser feito")
    relatorio = models.TextField("o que foi feito", blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=AGENDADO)
    valor_servico = models.DecimalField("mão de obra", max_digits=10, decimal_places=2, default=D0)
    deslocamento = models.DecimalField("taxa de deslocamento", max_digits=10, decimal_places=2, default=D0)

    @property
    def mao_de_obra(self):
        return self.valor_servico + self.deslocamento

    contrato = models.ForeignKey(Contrato, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name="atendimentos", help_text="Se for visita de contrato")
    orcamento = models.ForeignKey(Orcamento, on_delete=models.SET_NULL, null=True, blank=True)
    garantia_dias = models.PositiveIntegerField("garantia (dias)", default=90)
    forma_pagamento = models.CharField(max_length=10, choices=Venda.FORMAS, blank=True)
    concluido_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-agendado_para"]
        verbose_name = "serviço em campo"
        verbose_name_plural = "serviços em campo"

    def __str__(self):
        return f"Serviço {self.numero}"

    @property
    def valor_materiais(self):
        return sum((m.total for m in self.materiais.all()), D0)

    @property
    def total(self):
        return self.valor_servico + self.deslocamento + self.valor_materiais

    @property
    def fim_previsto(self):
        return self.agendado_para + timedelta(hours=float(self.duracao_horas))

    def save(self, *args, **kwargs):
        if not self.numero:
            ultimo = Atendimento.objects.aggregate(m=models.Max("numero"))["m"]
            self.numero = (ultimo or 0) + 1
        concluir = self.status == self.CONCLUIDO and not self.concluido_em
        if concluir:
            self.concluido_em = timezone.now()
        super().save(*args, **kwargs)
        if concluir:
            Lancamento.gerar_recebimento(self.total, f"Serviço {self.numero} · {self.get_tipo_display()}",
                                         self.cliente, atendimento=self, forma=self.forma_pagamento)


class MaterialAtendimento(models.Model):
    atendimento = models.ForeignKey(Atendimento, on_delete=models.CASCADE, related_name="materiais")
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade = models.PositiveIntegerField(default=1)
    preco_unitario = models.DecimalField(max_digits=10, decimal_places=2)
    numero_serie = models.CharField("nº de série", max_length=200, blank=True)

    @property
    def total(self):
        return self.preco_unitario * self.quantidade


class Lancamento(models.Model):
    """Conta a pagar ou a receber."""
    RECEBER, PAGAR = "receber", "pagar"
    TIPOS = [(RECEBER, "A receber"), (PAGAR, "A pagar")]
    tipo = models.CharField(max_length=8, choices=TIPOS)
    descricao = models.CharField("descrição", max_length=200)
    categoria = models.CharField(max_length=60, blank=True,
                                 help_text="Ex.: Aluguel, Fornecedores, Salários, Contratos, Serviços")
    cliente = models.ForeignKey(Cliente, on_delete=models.SET_NULL, null=True, blank=True)
    fornecedor = models.ForeignKey(Fornecedor, on_delete=models.SET_NULL, null=True, blank=True)
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    vencimento = models.DateField(default=timezone.localdate)
    pago_em = models.DateField("pago/recebido em", null=True, blank=True)
    forma_pagamento = models.CharField(max_length=15, choices=Venda.FORMAS + [("boleto", "Boleto"),
                                       ("transferencia", "Transferência")], blank=True)
    competencia = models.CharField(max_length=7, blank=True)
    contrato = models.ForeignKey(Contrato, on_delete=models.SET_NULL, null=True, blank=True)
    os = models.ForeignKey(OrdemServico, on_delete=models.SET_NULL, null=True, blank=True)
    atendimento = models.ForeignKey(Atendimento, on_delete=models.SET_NULL, null=True, blank=True)
    observacoes = models.TextField("observações", blank=True)

    class Meta:
        ordering = ["vencimento"]
        verbose_name = "lançamento financeiro"
        verbose_name_plural = "lançamentos financeiros"

    def __str__(self):
        return self.descricao

    @property
    def atrasado(self):
        return not self.pago_em and self.vencimento < timezone.localdate()

    @classmethod
    def gerar_recebimento(cls, valor, descricao, cliente, forma="", **origem):
        if not valor or cls.objects.filter(**origem).exists():
            return None
        return cls.objects.create(tipo=cls.RECEBER, descricao=descricao, categoria="Serviços", cliente=cliente,
                                  valor=valor, forma_pagamento=forma or "", **origem)



class Configuracao(models.Model):
    """Regras de preço da loja (uma linha só)."""
    margem_padrao = models.DecimalField("margem padrão (%)", max_digits=5, decimal_places=2, default=Decimal("35"),
                                        help_text="Margem sobre o preço de venda usada para sugerir preços")
    margem_minima = models.DecimalField("margem mínima (%)", max_digits=5, decimal_places=2, default=Decimal("15"),
                                        help_text="Abaixo disso o sistema avisa")
    arredondar_90 = models.BooleanField("terminar preços sugeridos em ,90", default=True)

    class Meta:
        verbose_name = "configuração de preços"
        verbose_name_plural = "configuração de preços"

    def __str__(self):
        return "Configuração de preços"

    @classmethod
    def atual(cls):
        return cls.objects.first() or cls.objects.create()


class MargemCategoria(models.Model):
    categoria = models.CharField(max_length=80, unique=True)
    margem = models.DecimalField("margem (%)", max_digits=5, decimal_places=2)
    margem_minima = models.DecimalField("margem mínima (%)", max_digits=5, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["categoria"]
        verbose_name = "margem por categoria"
        verbose_name_plural = "margens por categoria"

    def __str__(self):
        return f"{self.categoria}: {self.margem}%"


def margens_para(categoria):
    """(margem alvo, margem mínima) da categoria, ou as padrão."""
    cfg = Configuracao.atual()
    mc = MargemCategoria.objects.filter(categoria__iexact=categoria or "").first()
    if mc:
        return mc.margem, (mc.margem_minima if mc.margem_minima is not None else cfg.margem_minima)
    return cfg.margem_padrao, cfg.margem_minima


def preco_sugerido(custo, margem, arredondar=None):
    """Preço para ter `margem`% sobre o preço de venda: custo / (1 - margem)."""
    from decimal import ROUND_CEILING, ROUND_HALF_UP
    custo, margem = Decimal(custo), Decimal(margem)
    if margem >= 100:
        margem = Decimal("99")
    preco = custo / (1 - margem / 100)
    if arredondar is None:
        arredondar = Configuracao.atual().arredondar_90
    if arredondar and preco >= 5:
        inteiro = (preco - Decimal("0.90")).to_integral_value(ROUND_CEILING)
        return inteiro + Decimal("0.90")
    return preco.quantize(Decimal("0.01"), ROUND_HALF_UP)


def margem_de(custo, preco):
    if not preco:
        return None
    return ((Decimal(preco) - Decimal(custo)) / Decimal(preco) * 100).quantize(Decimal("0.1"))


class ProdutoFornecedor(models.Model):
    """Como o fornecedor chama o produto, para reconhecer nas próximas notas."""
    produto = models.ForeignKey(Produto, on_delete=models.CASCADE, related_name="codigos_fornecedor")
    fornecedor = models.ForeignKey(Fornecedor, on_delete=models.CASCADE)
    codigo = models.CharField("código no fornecedor", max_length=60)
    fator = models.PositiveIntegerField("unidades por embalagem", default=1)

    class Meta:
        unique_together = [("fornecedor", "codigo")]


class NotaEntrada(models.Model):
    RASCUNHO, LANCADA = "rascunho", "lancada"
    STATUS = [(RASCUNHO, "Conferindo"), (LANCADA, "Lançada no estoque")]
    chave = models.CharField(max_length=44, unique=True)
    numero = models.CharField("nº", max_length=12)
    serie = models.CharField(max_length=5, blank=True)
    emissao = models.DateTimeField("emissão", null=True, blank=True)
    fornecedor = models.ForeignKey(Fornecedor, on_delete=models.PROTECT, related_name="notas")
    valor_produtos = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    valor_frete = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    valor_ipi = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    valor_st = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    valor_desconto = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    valor_outros = models.DecimalField(max_digits=12, decimal_places=2, default=D0)

    @property
    def acrescimos(self):
        return self.valor_frete + self.valor_ipi + self.valor_st + self.valor_outros

    valor_total = models.DecimalField(max_digits=12, decimal_places=2, default=D0)
    duplicatas = models.JSONField(default=list, blank=True)
    xml = models.TextField()
    origem = models.CharField(max_length=10, default="xml")
    aviso = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default=RASCUNHO)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    criada_em = models.DateTimeField(auto_now_add=True)
    lancada_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-criada_em"]
        verbose_name = "nota de entrada"
        verbose_name_plural = "notas de entrada"

    def __str__(self):
        return f"NF {self.numero} · {self.fornecedor}"


class ItemNotaEntrada(models.Model):
    VINCULAR, NOVO, IGNORAR = "vincular", "novo", "ignorar"
    ACOES = [(VINCULAR, "Produto existente"), (NOVO, "Cadastrar novo"), (IGNORAR, "Não dar entrada")]
    nota = models.ForeignKey(NotaEntrada, on_delete=models.CASCADE, related_name="itens")
    n_item = models.PositiveIntegerField()
    codigo_fornecedor = models.CharField(max_length=60)
    ean = models.CharField(max_length=14, blank=True)
    descricao = models.CharField(max_length=250)
    ncm = models.CharField(max_length=8, blank=True)
    cfop = models.CharField(max_length=4, blank=True)
    unidade = models.CharField(max_length=6, blank=True)
    quantidade = models.DecimalField(max_digits=12, decimal_places=4)
    valor_unitario = models.DecimalField(max_digits=14, decimal_places=4)
    valor_produto = models.DecimalField(max_digits=12, decimal_places=2)
    valor_extras = models.DecimalField("frete+IPI+ST+outros-desconto", max_digits=12, decimal_places=2, default=D0)
    acao = models.CharField(max_length=10, choices=ACOES, default=NOVO)
    produto = models.ForeignKey(Produto, on_delete=models.SET_NULL, null=True, blank=True)
    fator = models.PositiveIntegerField("unidades por embalagem", default=1)
    categoria = models.CharField(max_length=80, blank=True)
    preco_venda = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["n_item"]

    @property
    def custo_total(self):
        return self.valor_produto + self.valor_extras

    @property
    def quantidade_estoque(self):
        return int((self.quantidade * self.fator).to_integral_value())

    @property
    def custo_unitario(self):
        q = self.quantidade * self.fator
        return (self.custo_total / q).quantize(Decimal("0.01")) if q else D0


# ---------------- Segurança ----------------

class TentativaLogin(models.Model):
    usuario = models.CharField(max_length=150, db_index=True)
    ip = models.GenericIPAddressField(null=True, db_index=True)
    sucesso = models.BooleanField(default=False)
    data = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-data"]
        verbose_name = "tentativa de login"
        verbose_name_plural = "tentativas de login"


class SegundoFator(models.Model):
    """Verificação em duas etapas (TOTP, app autenticador)."""
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="segundo_fator")
    segredo = models.CharField(max_length=64)
    ativo = models.BooleanField(default=False)
    ultimo_passo = models.BigIntegerField(default=0, help_text="impede reutilizar o mesmo código")
    codigos_reserva = models.JSONField(default=list, blank=True, help_text="hashes dos códigos de emergência")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "verificação em duas etapas"
        verbose_name_plural = "verificações em duas etapas"


class Auditoria(models.Model):
    data = models.DateTimeField(default=timezone.now, db_index=True)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    usuario_nome = models.CharField(max_length=150, blank=True)
    acao = models.CharField("ação", max_length=60, db_index=True)
    objeto = models.CharField(max_length=200, blank=True)
    detalhe = models.TextField(blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-data"]
        verbose_name = "registro de auditoria"
        verbose_name_plural = "registros de auditoria"

    def __str__(self):
        return f"{self.data:%d/%m/%Y %H:%M} {self.usuario_nome} {self.acao}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Registros de auditoria não podem ser alterados.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Registros de auditoria não podem ser apagados.")
