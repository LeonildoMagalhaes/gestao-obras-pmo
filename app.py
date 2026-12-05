from datetime import date
import streamlit as st
from supabase import create_client, Client
from regras_negocio import (
    LISTA_UFS,
    LISTA_MODALIDADES,
    LISTA_SITUACOES,
    calcular_nivel
)
from modulo_carteira import renderizar_carteira_e_mapa
from modulo_medicoes import renderizar_modulo_medicoes
from modulo_graficos import renderizar_modulo_graficos
from modulo_usuarios import renderizar_modulo_usuarios

st.set_page_config(
    page_title="PMO Infraestrutura | Gestão de Obras",
    page_icon="🏗️",
    layout="wide"
)


@st.cache_resource
def init_supabase() -> Client:
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


supabase = init_supabase()

# Fluxo de Redefinição de Senha via link de e-mail
if "code" in st.query_params:
    try:
        supabase.auth.exchange_code_for_session({"auth_code": st.query_params["code"]})
        st.session_state["redefinindo_senha"] = True
        st.query_params.clear()
    except Exception:
        st.error("O link de recuperação expirou ou já foi utilizado. Solicite um novo.")
        st.query_params.clear()

if st.session_state.get("redefinindo_senha", False):
    col1, col2, col3 = st.columns([1, 1.2, 1])
    with col2:
        st.markdown("## 🔑 Criar Nova Senha")
        with st.form("form_nova_senha"):
            nova_senha = st.text_input("Nova Senha (mínimo 6 caracteres)", type="password")
            confirmar_senha = st.text_input("Confirme a Nova Senha", type="password")
            salvar_senha = st.form_submit_button("Salvar Nova Senha", use_container_width=True)

            if salvar_senha:
                if len(nova_senha) < 6:
                    st.warning("A senha deve ter pelo menos 6 caracteres.")
                elif nova_senha != confirmar_senha:
                    st.warning("As senhas não coincidem.")
                else:
                    supabase.auth.update_user({"password": nova_senha})
                    st.session_state["redefinindo_senha"] = False
                    st.success("Senha atualizada com sucesso! Faça login abaixo.")
                    st.rerun()
    st.stop()


def verificar_login():
    if st.session_state.get("autenticado", False):
        return True

    col1, col2, col3 = st.columns([1, 1.2, 1])
    with col2:
        st.markdown("## 🏗️ PMO Infraestrutura")
        st.caption("Acesso restrito ao painel de acompanhamento físico-financeiro.")

        aba_entrar, aba_recuperar = st.tabs(["🔐 Entrar", "📧 Esqueci minha senha"])

        with aba_entrar:
            with st.form("form_login"):
                email = st.text_input("E-mail")
                senha = st.text_input("Senha", type="password")
                entrar = st.form_submit_button("Entrar no Sistema", use_container_width=True)

                if entrar:
                    if not email.strip() or not senha:
                        st.warning("Informe seu e-mail e sua senha.")
                    else:
                        try:
                            auth_resp = supabase.auth.sign_in_with_password({
                                "email": email.strip(),
                                "password": senha
                            })
                            user_email = auth_resp.user.email
                            perfil_resp = supabase.table("perfis").select("*").eq("email", user_email).execute()
                            dados_perfil = perfil_resp.data[0] if perfil_resp.data else None

                            if not dados_perfil:
                                st.error("Usuário autenticado, mas sem perfil cadastrado na tabela 'perfis'.")
                            else:
                                st.session_state["autenticado"] = True
                                st.session_state["usuario_email"] = dados_perfil["email"]
                                st.session_state["usuario_nome"] = dados_perfil["nome"]
                                st.session_state["perfil"] = dados_perfil.get("perfil") or "consulta"
                                st.session_state["empreendimentos_permitidos"] = dados_perfil.get("empreendimentos_permitidos") or []
                                st.rerun()
                        except Exception:
                            st.error("E-mail ou senha incorretos.")

        with aba_recuperar:
            with st.form("form_recuperar"):
                st.write("Digite o e-mail cadastrado para receber um link de redefinição de senha:")
                email_rec = st.text_input("E-mail cadastrado")
                enviar_rec = st.form_submit_button("Enviar link de recuperação", use_container_width=True)

                if enviar_rec:
                    if not email_rec.strip():
                        st.warning("Digite um e-mail válido.")
                    else:
                        try:
                            supabase.auth.reset_password_for_email(email_rec.strip())
                            st.success("Se o e-mail estiver cadastrado, você receberá um link de recuperação em instantes.")
                        except Exception as e:
                            st.error(f"Não foi possível enviar o e-mail agora: {e}")

    return False


if not verificar_login():
    st.stop()

usuario_email = st.session_state.get("usuario_email", "")

# Sincroniza perfil e lista de obras permitidas a cada recarregamento
if usuario_email:
    p_sync = supabase.table("perfis").select("perfil, empreendimentos_permitidos").eq("email", usuario_email).execute()
    if p_sync.data:
        st.session_state["perfil"] = p_sync.data[0].get("perfil") or "consulta"
        st.session_state["empreendimentos_permitidos"] = p_sync.data[0].get("empreendimentos_permitidos") or []

perfil_usuario = st.session_state.get("perfil", "consulta")
empreendimentos_permitidos = list(st.session_state.get("empreendimentos_permitidos") or [])
set_permitidos = set(empreendimentos_permitidos)

eh_master = perfil_usuario == "master"
pode_cadastrar_emp = perfil_usuario in ("master", "editor")


def pode_editar_emp(emp_id: str) -> bool:
    return eh_master or (perfil_usuario == "editor" and emp_id in set_permitidos)


# Barra Lateral
with st.sidebar:
    st.markdown("### 🏗️ Gestão de Obras")
    st.caption(f"Olá, **{st.session_state.get('usuario_nome')}**")
    st.caption(f"`{usuario_email}`")

    if eh_master:
        st.success("Perfil: 👑 Master (Administração)")
    elif perfil_usuario == "editor":
        st.success(f"Perfil: ✏️ Editor ({len(set_permitidos)} obra(s))")
    else:
        st.info("Perfil: 👁️ Somente Consulta")

    opcoes_menu = [
        "📋 Empreendimentos & Contratos",
        "📐 Metas, Submetas & Medições",
        "📈 Curva S & Cronograma (Gantt)"
    ]
    if eh_master:
        opcoes_menu.append("👥 Gestão de Usuários")

    pagina = st.radio(
        "Navegação",
        opcoes_menu,
        label_visibility="collapsed"
    )
    st.divider()
    if st.button("Sair (Logout)", use_container_width=True):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()

# Carregamento base de Empreendimentos e Contratos (visibilidade global para todos os perfis)
resp_emp = supabase.table("empreendimentos").select("*").order("created_at", desc=True).execute()
empreendimentos = resp_emp.data or []

resp_cont = supabase.table("contratos").select("*").execute()
contratos = resp_cont.data or []

if pagina == "👥 Gestão de Usuários" and eh_master:
    renderizar_modulo_usuarios(supabase, usuario_email, empreendimentos)
    st.stop()

if pagina == "📐 Metas, Submetas & Medições":
    renderizar_modulo_medicoes(
        supabase,
        empreendimentos,
        contratos,
        perfil_usuario=perfil_usuario,
        empreendimentos_permitidos=empreendimentos_permitidos,
        usuario_email=usuario_email
    )
    st.stop()

if pagina == "📈 Curva S & Cronograma (Gantt)":
    renderizar_modulo_graficos(
        supabase,
        empreendimentos,
        contratos,
        perfil_usuario=perfil_usuario,
        empreendimentos_permitidos=empreendimentos_permitidos,
        usuario_email=usuario_email
    )
    st.stop()
