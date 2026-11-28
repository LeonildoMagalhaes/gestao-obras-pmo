from datetime import date
import pandas as pd
import streamlit as st
from supabase import create_client, Client
from regras_negocio import (
    LISTA_UFS,
    LISTA_MODALIDADES,
    LISTA_SITUACOES,
    calcular_nivel
)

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

# Tela de Login e Recuperação de Senha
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
                                st.session_state["usuario_email"] = user_email
                                st.session_state["usuario_nome"] = dados_perfil["nome"]
                                st.session_state["perfil"] = dados_perfil["perfil"]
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

eh_editor = st.session_state.get("perfil") == "editor"

# Barra Lateral
with st.sidebar:
    st.markdown("### 🏗️ Gestão de Obras")
    st.caption(f"Olá, **{st.session_state.get('usuario_nome')}**")
    st.caption(f"`{st.session_state.get('usuario_email')}`")

    if eh_editor:
        st.success("Perfil: ✏️ Edição Completa")
    else:
        st.info("Perfil: 👁️ Somente Consulta")

    st.radio("Navegação", ["📋 Empreendimentos & Contratos"], label_visibility="collapsed")
    st.divider()
    if st.button("Sair (Logout)", use_container_width=True):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()

# Painel Principal
st.title("📋 Carteira de Empreendimentos")

resp_emp = supabase.table("empreendimentos").select("*").order("created_at", desc=True).execute()
empreendimentos = resp_emp.data or []

resp_cont = supabase.table("contratos").select("*").execute()
contratos = resp_cont.data or []

def renderizar_carteira():
    if not empreendimentos:
        st.info("Nenhum empreendimento cadastrado ainda.")
        return

    linhas = []
    for emp in empreendimentos:
        contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp["id"]]
        valor_global = sum(float(c["valor_contrato"]) for c in contratos_emp)
        valor_repasse = float(emp["valor_repasse"]) if emp.get("valor_repasse") is not None else 0.0

        linhas.append({
            "Transferegov": emp["numero_transferegov"],
            "UF": emp.get("uf") or "-",
            "Município": emp.get("municipio") or "-",
            "Descrição": emp["descricao"],
            "Modalidade": emp.get("modalidade") or "-",
            "Nível": emp.get("nivel") or "-",
            "Situação": emp.get("situacao") or "-",
            "Ação / PO": f"{emp.get('acao') or '-'} / {emp.get('po') or '-'}",
            "Id_Governa": emp.get("id_governa") or "-",
            "Vigência": f"{emp.get('vigencia_inicio') or '?'} a {emp.get('vigencia_fim') or '?'}",
            "Valor Repasse (R$)": valor_repasse,
            "Qtd. Contratos": len(contratos_emp),
            "Valor Global (R$)": valor_global
        })

    df_carteira = pd.DataFrame(linhas)
    total_fmt = f"R$ {df_carteira['Valor Global (R$)'].sum():,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    st.metric("Valor Total da Carteira (Contratado)", total_fmt)
    st.dataframe(
        df_carteira,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Valor Repasse (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            "Valor Global (R$)": st.column_config.NumberColumn(format="R$ %.2f")
        }
    )

if eh_editor:
    aba_carteira, aba_novo_emp, aba_novo_contrato = st.tabs([
        "📊 Carteira Cadastrada",
        "➕ Novo Empreendimento",
        "📄 Vincular Contrato"
    ])

    with aba_carteira:
        renderizar_carteira()

    with aba_novo_emp:
        with st.form("form_empreendimento", clear_on_submit=True):
            st.subheader("Dados do Instrumento e Localização")
            c1, c2, c3, c4 = st.columns(4)
            numero_transferegov = c1.text_input("Nº Transferegov *")
            acao = c2.text_input("Ação")
            po = c3.text_input("PO")
            id_governa = c4.text_input("Id_Governa")

            descricao = st.text_input("Descrição do Empreendimento *")

            loc1, loc2, loc3, loc4 = st.columns([1, 2, 2, 2])
            uf = loc1.selectbox("UF *", LISTA_UFS, index=None, placeholder="UF")
            municipio = loc2.text_input("Município *")
            modalidade = loc3.selectbox("Modalidade *", LISTA_MODALIDADES)
            situacao = loc4.selectbox("Situação *", LISTA_SITUACOES, index=1)

            d1, d2, d3, d4, d5 = st.columns(5)
            valor_repasse = d1.number_input(
                "Valor de Repasse (R$)",
                min_value=0.0,
                step=1000.0,
                format="%.2f",
                help="Define automaticamente o Nível nos Termos de Compromisso (Portaria Conjunta nº 32/2024)."
            )
            vigencia_inicio = d2.date_input("Início da Vigência", value=date.today(), format="DD/MM/YYYY")
            vigencia_fim = d3.date_input("Término da Vigência", value=date.today(), format="DD/MM/YYYY")
            latitude = d4.number_input("Latitude (Decimal)", value=None, format="%.6f", placeholder="Ex: -12.971111")
            longitude = d5.number_input("Longitude (Decimal)", value=None, format="%.6f", placeholder="Ex: -38.510833")

            salvar_emp = st.form_submit_button("Salvar Empreendimento", type="primary")
            if salvar_emp:
                if not numero_transferegov.strip() or not descricao.strip() or not uf or not municipio.strip():
                    st.warning("Preencha os campos obrigatórios: **Nº Transferegov**, **Descrição**, **UF** e **Município**.")
                else:
                    repasse_valido = valor_repasse if valor_repasse > 0 else None
                    nivel_calculado = calcular_nivel(modalidade, repasse_valido)

                    dados_emp = {
                        "numero_transferegov": numero_transferegov.strip(),
                        "acao": acao.strip() or None,
                        "po": po.strip() or None,
                        "id_governa": id_governa.strip() or None,
                        "descricao": descricao.strip(),
                        "uf": uf,
                        "municipio": municipio.strip(),
                        "modalidade": modalidade,
                        "situacao": situacao,
                        "valor_repasse": repasse_valido,
                        "nivel": nivel_calculado,
                        "vigencia_inicio": vigencia_inicio.isoformat(),
                        "vigencia_fim": vigencia_fim.isoformat(),
                        "latitude": latitude,
                        "longitude": longitude
                    }
                    supabase.table("empreendimentos").insert(dados_emp).execute()
                    st.success(f"Empreendimento cadastrado com sucesso! Classificação: **{nivel_calculado}**.")
                    st.rerun()

    with aba_novo_contrato:
        if not empreendimentos:
            st.info("Cadastre primeiro um empreendimento para vincular contratos.")
        else:
            opcoes_emp = {
                f"{e['numero_transferegov']} - {e['descricao']}": e["id"]
                for e in empreendimentos
            }
            with st.form("form_contrato", clear_on_submit=True):
                st.subheader("Adicionar Contrato ao Instrumento")
                emp_selecionado = st.selectbox("Selecione o Empreendimento *", list(opcoes_emp.keys()))
                cc1, cc2, cc3 = st.columns(3)
                tipo_contrato = cc1.selectbox("Tipo de Contrato *", ["Execução", "Supervisão", "Gerenciamento", "Projeto", "Outro"])
                numero_contrato = cc2.text_input("Número do Contrato")
                valor_contrato = cc3.number_input("Valor do Contrato (R$) *", min_value=0.0, step=1000.0, format="%.2f")

                salvar_cont = st.form_submit_button("Vincular Contrato", type="primary")
                if salvar_cont:
                    if valor_contrato <= 0:
                        st.warning("Informe um valor de contrato maior que zero.")
                    else:
                        dados_cont = {
                            "empreendimento_id": opcoes_emp[emp_selecionado],
                            "tipo_contrato": tipo_contrato,
                            "numero_contrato": numero_contrato.strip() or None,
                            "valor_contrato": valor_contrato
                        }
                        supabase.table("contratos").insert(dados_cont).execute()
                        st.success("Contrato vinculado! O Valor Global do empreendimento foi atualizado.")
                        st.rerun()
else:
    renderizar_carteira()
