"""Segurança: perfis de acesso, bloqueio de login, verificação em duas etapas e auditoria."""
import logging
import secrets
import threading
from datetime import timedelta

import pyotp
import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login as auth_login
from django.contrib.auth.hashers import check_password, make_password
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import resolve, reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

log = logging.getLogger("loja.seguranca")
_local = threading.local()

GERENTE, VENDEDOR, TECNICO = "Gerente", "Vendedor", "Técnico"
V, T = VENDEDOR, TECNICO

# Quem pode abrir cada tela, além do gerente (que pode tudo). Tela fora da lista = só gerente.
PERMISSOES = {
    "painel": {V, T}, "pdv": {V}, "abrir_caixa": {V}, "fechar_caixa": {V}, "finalizar_venda": {V},
    "vendas": {V}, "venda": {V}, "venda_nota": {V},
    "orcamentos": {V, T}, "orcamento": {V, T}, "orcamento_novo": {V, T}, "orcamento_imprimir": {V, T},
    "orcamento_converter": {V, T},
    "ordens": {V, T}, "os": {V, T}, "os_nova": {V, T}, "os_avancar": {V, T}, "os_imprimir": {V, T}, "os_peca": {T},
    "atendimentos": {V, T}, "atendimento": {V, T}, "atendimento_novo": {V, T}, "atendimento_status": {T},
    "atendimento_material": {T}, "atendimento_imprimir": {V, T}, "agenda": {V, T},
    "clientes": {V, T}, "cliente": {V, T}, "cliente_novo": {V, T},
    "produtos": {V, T}, "historico_estoque": {V, T}, "garantia": {V, T},
    "contratos": {V, T},
}
# Telas abertas a qualquer usuário logado (ou sem login)
LIVRES = {"login", "logout", "login_codigo", "configurar_2fa", "trocar_senha", "trocar_senha_ok"}


def perfis(user):
    if not user.is_authenticated:
        return set()
    if user.is_superuser or user.is_staff:
        return {GERENTE}
    return set(user.groups.values_list("name", flat=True))


def pode(user, url_name):
    if url_name in LIVRES:
        return True
    p = perfis(user)
    return GERENTE in p or bool(p & PERMISSOES.get(url_name, set()))


def ip_do(request):
    encaminhado = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if encaminhado and not settings.DEBUG:
        return encaminhado.split(",")[-1].strip()  # o proxy da hospedagem acrescenta o IP real no fim
    return request.META.get("REMOTE_ADDR")


def auditar(acao, objeto="", detalhe="", usuario=None, request=None):
    from .models import Auditoria
    request = request or getattr(_local, "request", None)
    if usuario is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        usuario = request.user
    Auditoria.objects.create(usuario=usuario if usuario and usuario.pk else None,
                             usuario_nome=(usuario.get_username() if usuario else ""), acao=acao,
                             objeto=str(objeto)[:200], detalhe=str(detalhe)[:2000],
                             ip=ip_do(request) if request is not None else None)
    log.info("auditoria %s %s %s", usuario, acao, objeto)


class SegurancaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _local.request = request
        try:
            resposta = self.get_response(request)
        finally:
            _local.request = None
        resposta.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        resposta.setdefault("Permissions-Policy", settings.PERMISSIONS_POLICY)
        if request.user.is_authenticated:
            resposta.setdefault("Cache-Control", "no-store")  # telas com dados não ficam no cache do navegador
        return resposta

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path.startswith(settings.STATIC_URL if settings.STATIC_URL.startswith("/") else "/" +
                                   settings.STATIC_URL) or not request.user.is_authenticated:
            return None
        match = request.resolver_match
        nome = match.url_name if match else None
        admin = bool(match and match.app_name == "admin")
        user = request.user
        if (settings.EXIGIR_2FA_GERENTE and GERENTE in perfis(user) and nome not in LIVRES
                and not getattr(getattr(user, "segundo_fator", None), "ativo", False)):
            messages.warning(request, "Por segurança, gerentes precisam ativar a verificação em duas etapas antes "
                                      "de continuar.")
            return redirect("configurar_2fa")
        if admin:
            return None if user.is_staff else self._negar(request, "admin")
        if nome and not pode(user, nome):
            return self._negar(request, nome)
        return None

    def _negar(self, request, nome):
        auditar("acesso_negado", request.path, nome, request=request)
        return HttpResponseForbidden(render(request, "loja/403.html").content)


# ---------- Login com bloqueio e segunda etapa ----------

def _bloqueado(usuario, ip):
    from .models import TentativaLogin
    desde = timezone.now() - timedelta(minutes=settings.LOGIN_JANELA_MINUTOS)
    falhas = TentativaLogin.objects.filter(sucesso=False, data__gte=desde)
    limite = settings.LOGIN_MAX_TENTATIVAS
    return (falhas.filter(usuario__iexact=usuario).count() >= limite or
            (ip and falhas.filter(ip=ip).count() >= limite * 3))


def _registrar(usuario, ip, sucesso):
    from .models import TentativaLogin
    TentativaLogin.objects.create(usuario=usuario[:150], ip=ip, sucesso=sucesso)


def _destino(request):
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return reverse("painel")


def entrar(request):
    erro = ""
    if request.method == "POST":
        usuario = (request.POST.get("username") or "").strip()
        ip = ip_do(request)
        if _bloqueado(usuario, ip):
            erro = (f"Muitas tentativas erradas. Por segurança o acesso foi bloqueado por "
                    f"{settings.LOGIN_JANELA_MINUTOS} minutos.")
            auditar("login_bloqueado", usuario, request=request)
        else:
            user = authenticate(request, username=usuario, password=request.POST.get("password") or "")
            if user is None:
                _registrar(usuario, ip, False)
                auditar("login_falhou", usuario, request=request)
                erro = "Usuário ou senha incorretos."
                if _bloqueado(usuario, ip):
                    erro += f" Acesso bloqueado por {settings.LOGIN_JANELA_MINUTOS} minutos."
            elif getattr(getattr(user, "segundo_fator", None), "ativo", False):
                request.session.cycle_key()
                request.session["2fa_usuario"] = user.pk
                request.session["2fa_desde"] = timezone.now().timestamp()
                request.session["2fa_next"] = _destino(request)
                return redirect("login_codigo")
            else:
                _registrar(usuario, ip, True)
                auth_login(request, user)
                auditar("login", usuario, usuario=user, request=request)
                return redirect(_destino(request))
    return render(request, "registration/login.html", {"erro": erro, "next": request.GET.get("next", "")})


def _verificar_codigo(sf, codigo):
    codigo = (codigo or "").replace(" ", "").strip()
    if codigo.isdigit() and len(codigo) == 6:
        totp = pyotp.TOTP(sf.segredo)
        agora = int(timezone.now().timestamp()) // 30
        for passo in (agora - 1, agora, agora + 1):
            if passo > sf.ultimo_passo and secrets.compare_digest(totp.at(passo * 30), codigo):
                sf.ultimo_passo = passo
                sf.save(update_fields=["ultimo_passo"])
                return True
        return False
    for i, h in enumerate(sf.codigos_reserva):
        if check_password(codigo.upper(), h):
            sf.codigos_reserva.pop(i)
            sf.save(update_fields=["codigos_reserva"])
            auditar("2fa_codigo_reserva_usado", sf.usuario, f"restam {len(sf.codigos_reserva)}", usuario=sf.usuario)
            return True
    return False


def entrar_codigo(request):
    pk = request.session.get("2fa_usuario")
    if not pk or timezone.now().timestamp() - request.session.get("2fa_desde", 0) > 300:
        request.session.pop("2fa_usuario", None)
        messages.error(request, "Tempo esgotado. Entre de novo.")
        return redirect("login")
    user = get_user_model().objects.get(pk=pk)
    ip, erro = ip_do(request), ""
    if request.method == "POST":
        if _bloqueado(user.get_username(), ip):
            erro = f"Muitas tentativas erradas. Acesso bloqueado por {settings.LOGIN_JANELA_MINUTOS} minutos."
        elif _verificar_codigo(user.segundo_fator, request.POST.get("codigo")):
            destino = request.session.get("2fa_next") or reverse("painel")
            for k in ("2fa_usuario", "2fa_desde", "2fa_next"):
                request.session.pop(k, None)
            _registrar(user.get_username(), ip, True)
            user.backend = "django.contrib.auth.backends.ModelBackend"
            auth_login(request, user)
            auditar("login", user, "com verificação em duas etapas", usuario=user, request=request)
            return redirect(destino)
        else:
            _registrar(user.get_username(), ip, False)
            auditar("2fa_falhou", user, usuario=user, request=request)
            erro = "Código incorreto."
    return render(request, "registration/login_codigo.html", {"erro": erro})


def configurar_2fa(request):
    from .models import SegundoFator
    if not request.user.is_authenticated:
        return redirect("login")
    sf, _ = SegundoFator.objects.get_or_create(usuario=request.user, defaults={"segredo": pyotp.random_base32()})
    erro, codigos = "", None
    if sf.ativo:
        if request.method == "POST" and request.POST.get("acao") == "refazer":
            if request.user.check_password(request.POST.get("senha") or ""):
                sf.segredo, sf.ativo, sf.codigos_reserva = pyotp.random_base32(), False, []
                sf.save()
                auditar("2fa_refeito", request.user)
                return redirect("configurar_2fa")
            erro = "Senha incorreta."
        return render(request, "registration/2fa.html", {"ativo": True, "restantes": len(sf.codigos_reserva),
                                                         "erro": erro})
    if request.method == "POST":
        if pyotp.TOTP(sf.segredo).verify((request.POST.get("codigo") or "").replace(" ", ""), valid_window=1):
            codigos = [secrets.token_hex(4).upper() for _ in range(8)]
            sf.codigos_reserva = [make_password(c) for c in codigos]
            sf.ativo = True
            sf.ultimo_passo = int(timezone.now().timestamp()) // 30
            sf.save()
            auditar("2fa_ativado", request.user)
            return render(request, "registration/2fa.html", {"codigos": codigos})
        erro = "Código incorreto. Confira se o horário do celular está certo e tente de novo."
    uri = pyotp.TOTP(sf.segredo).provisioning_uri(name=request.user.get_username(), issuer_name=settings.LOJA_NOME)
    return render(request, "registration/2fa.html", {
        "qr": segno.make(uri, error="m").svg_data_uri(scale=5, dark="#0f172a"),
        "segredo": " ".join(sf.segredo[i:i + 4] for i in range(0, len(sf.segredo), 4)), "erro": erro})
