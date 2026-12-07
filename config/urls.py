from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect
from django.urls import include, path

from loja import seguranca

admin.site.site_header = "Administração da loja"
# O login do /admin passa pelo mesmo login com bloqueio e verificação em duas etapas
admin.site.login = lambda request, extra_context=None: redirect(f"/entrar/?next={request.get_full_path()}")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("entrar/", seguranca.entrar, name="login"),
    path("entrar/codigo/", seguranca.entrar_codigo, name="login_codigo"),
    path("seguranca/duas-etapas/", seguranca.configurar_2fa, name="configurar_2fa"),
    path("senha/", auth_views.PasswordChangeView.as_view(template_name="registration/senha.html",
                                                         success_url="/senha/ok/"), name="trocar_senha"),
    path("senha/ok/", auth_views.PasswordChangeDoneView.as_view(template_name="registration/senha_ok.html"),
         name="trocar_senha_ok"),
    path("sair/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("loja.urls")),
]
