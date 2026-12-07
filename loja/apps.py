from django.apps import AppConfig


class LojaConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "loja"
    verbose_name = "Loja"

    def ready(self):
        from . import auditoria  # noqa: F401  (liga os registros automáticos)
        criar_perfis_apos_migrar()


def criar_perfis_apos_migrar():
    from django.db.models.signals import post_migrate

    def criar(sender, **kw):
        if sender.name != "loja":
            return
        from django.contrib.auth.models import Group
        for nome in ("Vendedor", "Técnico"):
            Group.objects.get_or_create(name=nome)

    post_migrate.connect(criar, weak=False)
