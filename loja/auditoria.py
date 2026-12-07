"""Registra automaticamente as operações sensíveis no log de auditoria."""
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_out
from django.db.models.signals import m2m_changed, post_save, pre_save
from django.dispatch import receiver

from .models import Lancamento, MovimentoEstoque, NotaEntrada, Produto, Venda
from .seguranca import auditar

User = get_user_model()


@receiver(user_logged_out)
def _saiu(sender, request, user, **kw):
    if user:
        auditar("logout", user, usuario=user, request=request)


@receiver(pre_save, sender=Produto)
def _preco(sender, instance, **kw):
    if not instance.pk:
        return
    antes = Produto.objects.filter(pk=instance.pk).values("preco", "custo", "estoque").first()
    if not antes:
        return
    mudou = [f"{c}: {antes[c]} → {getattr(instance, c)}" for c in ("preco", "custo")
             if antes[c] is not None and getattr(instance, c) is not None and
             str(round(antes[c], 2)) != str(round(getattr(instance, c), 2))]
    if mudou:
        auditar("produto_alterado", instance.nome, "; ".join(mudou))


@receiver(post_save, sender=Produto)
def _produto_novo(sender, instance, created, **kw):
    if created:
        auditar("produto_criado", instance.nome, f"preço {instance.preco}, custo {instance.custo}")


@receiver(post_save, sender=Venda)
def _venda(sender, instance, created, update_fields=None, **kw):
    if created:
        detalhe = f"total {instance.total} ({instance.get_forma_pagamento_display()})"
        if instance.desconto:
            detalhe += f", desconto {instance.desconto}"
        auditar("venda", f"Venda {instance.pk}", detalhe)
    elif update_fields and "status" in update_fields and instance.status == Venda.CANCELADA:
        auditar("venda_cancelada", f"Venda {instance.pk}", f"total {instance.total}")


@receiver(post_save, sender=MovimentoEstoque)
def _estoque(sender, instance, created, **kw):
    if created and instance.tipo == MovimentoEstoque.AJUSTE:
        auditar("estoque_ajustado", instance.produto, f"{instance.quantidade:+d} · {instance.observacao}")


@receiver(pre_save, sender=Lancamento)
def _lancamento(sender, instance, **kw):
    if instance.pk:
        antes = Lancamento.objects.filter(pk=instance.pk).values("pago_em", "valor").first()
        if antes and not antes["pago_em"] and instance.pago_em:
            auditar("conta_baixada", instance.descricao, f"{instance.get_tipo_display()} {instance.valor}")
        elif antes and antes["valor"] != instance.valor:
            auditar("conta_alterada", instance.descricao, f"valor {antes['valor']} → {instance.valor}")


@receiver(post_save, sender=NotaEntrada)
def _nota(sender, instance, update_fields=None, **kw):
    if update_fields and "status" in update_fields and instance.status == NotaEntrada.LANCADA:
        auditar("nota_lancada", instance, f"total {instance.valor_total}")


@receiver(pre_save, sender=User)
def _usuario(sender, instance, **kw):
    if not instance.pk:
        return
    antes = User.objects.filter(pk=instance.pk).values("is_staff", "is_superuser", "is_active", "password").first()
    if not antes:
        return
    for campo, nome in (("is_staff", "gerente"), ("is_superuser", "superusuário"), ("is_active", "ativo")):
        if antes[campo] != getattr(instance, campo):
            auditar("usuario_permissao", instance.get_username(), f"{nome}: {antes[campo]} → {getattr(instance, campo)}")
    if antes["password"] != instance.password and antes["password"]:
        auditar("senha_alterada", instance.get_username())


@receiver(post_save, sender=User)
def _usuario_novo(sender, instance, created, **kw):
    if created:
        auditar("usuario_criado", instance.get_username(), "gerente" if instance.is_staff else "")


@receiver(m2m_changed, sender=User.groups.through)
def _grupos(sender, instance, action, pk_set, **kw):
    if action in ("post_add", "post_remove") and isinstance(instance, User):
        from django.contrib.auth.models import Group
        nomes = ", ".join(Group.objects.filter(pk__in=pk_set or []).values_list("name", flat=True))
        auditar("usuario_perfil", instance.get_username(), f"{'adicionado' if action == 'post_add' else 'removido'}: {nomes}")

