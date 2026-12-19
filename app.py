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
from modulo_briefing import renderizar_modulo_briefing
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
            if st.form_submit_button("Salvar Nova Senha", use_container_width=True):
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
                if st.form_submit_button("Entrar no Sistema", use_container_width=True):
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
                if st.form_submit_button("Enviar link de recuperação", use_container_width=True):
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
        "📈 Curva S & Cronograma (Gantt)",
        "📄 Briefing do Empreendimento",
    ]
    if eh_master:
        opcoes_menu.append("👥 Gestão de Usuários")

    pagina = st.radio("Navegação", opcoes_menu, label_visibility="collapsed")
    st.divider()
    if st.button("Sair (Logout)", use_container_width=True):
        supabase.auth.sign_out()
        st.session_state.clear()
        st.rerun()

resp_emp = supabase.table("empreendimentos").select("*").order("created_at", desc=True).execute()
empreendimentos = resp_emp.data or []

resp_cont = supabase.table("contratos").select("*").execute()
contratos = resp_cont.data or []

if pagina == "👥 Gestão de Usuários" and eh_master:
    renderizar_modulo_usuarios(supabase, usuario_email, empreendimentos)
    st.stop()

if pagina == "📐 Metas, Submetas & Medições":
    renderizar_modulo_medicoes(
        supabase, empreendimentos, contratos,
        perfil_usuario=perfil_usuario,
        empreendimentos_permitidos=empreendimentos_permitidos,
        usuario_email=usuario_email
    )
    st.stop()

if pagina == "📄 Briefing do Empreendimento":
    renderizar_modulo_briefing(
        supabase, empreendimentos, contratos,
        perfil_usuario=perfil_usuario,
        empreendimentos_permitidos=empreendimentos_permitidos,
        usuario_email=usuario_email
    )
elif pagina == "📈 Curva S & Cronograma (Gantt)":
    renderizar_modulo_graficos(
        supabase, empreendimentos, contratos,
        perfil_usuario=perfil_usuario,
        empreendimentos_permitidos=empreendimentos_permitidos,
        usuario_email=usuario_email
    )
    st.stop()

st.title("📋 Carteira de Empreendimentos")


def _fmt_moeda_local(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_rotulo_emp(emp: dict) -> str:
    codigo = emp.get("numero_transferegov") or "Sem Transferegov"
    return f"{codigo} - {emp['descricao']}"


def formatar_rotulo_contrato(c: dict) -> str:
    num = c.get("numero_contrato") or "Sem número"
    return f"{c.get('tipo_contrato') or 'Contrato'} | Nº {num} ({_fmt_moeda_local(float(c['valor_contrato']))})"


if pode_cadastrar_emp:
    empreendimentos_editaveis = [e for e in empreendimentos if pode_editar_emp(e["id"])]

    aba_carteira, aba_novo_emp, aba_editar_emp, aba_novo_contrato, aba_editar_contrato = st.tabs([
        "📊 Carteira & Mapa",
        "➕ Novo Empreendimento",
        "✏️ Editar Empreendimento",
        "📄 Vincular Contrato",
        "📝 Editar Contrato"
    ])

    with aba_carteira:
        renderizar_carteira_e_mapa(supabase, empreendimentos, contratos)

    with aba_novo_emp:
        with st.form("form_empreendimento", clear_on_submit=True):
            st.subheader("Dados do Instrumento e Localização")
            c1, c2, c3, c4 = st.columns(4)
            numero_transferegov = c1.text_input("Nº Transferegov", placeholder="Opcional (ex: PUC)")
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
            valor_repasse = d1.number_input("Valor de Repasse (R$)", min_value=0.0, step=1000.0, format="%.2f")
            vigencia_inicio = d2.date_input("Início da Vigência", value=date.today(), format="DD/MM/YYYY")
            vigencia_fim = d3.date_input("Término da Vigência", value=date.today(), format="DD/MM/YYYY")
            latitude = d4.number_input("Latitude (Decimal)", value=None, format="%.6f", placeholder="Ex: -12.971111")
            longitude = d5.number_input("Longitude (Decimal)", value=None, format="%.6f", placeholder="Ex: -38.510833")

            if st.form_submit_button("Salvar Empreendimento", type="primary"):
                if not descricao.strip() or not uf or not municipio.strip():
                    st.warning("Preencha os campos obrigatórios: **Descrição**, **UF** e **Município**.")
                else:
                    repasse_valido = valor_repasse if valor_repasse > 0 else None
                    nivel_calculado = calcular_nivel(modalidade, repasse_valido)
                    dados_emp = {
                        "numero_transferegov": numero_transferegov.strip() or None,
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
                        "longitude": longitude,
                        "criado_por": usuario_email,
                        "atualizado_por": usuario_email
                    }
                    resp_ins = supabase.table("empreendimentos").insert(dados_emp).execute()

                    if perfil_usuario == "editor" and resp_ins.data:
                        novo_id = resp_ins.data[0].get("id")
                        if novo_id and novo_id not in empreendimentos_permitidos:
                            nova_lista_perm = empreendimentos_permitidos + [novo_id]
                            supabase.table("perfis").update({
                                "empreendimentos_permitidos": nova_lista_perm
                            }).eq("email", usuario_email).execute()
                            st.session_state["empreendimentos_permitidos"] = nova_lista_perm

                    st.success(f"Empreendimento cadastrado com sucesso! Classificação: **{nivel_calculado}**.")
                    st.rerun()

    with aba_editar_emp:
        if not empreendimentos_editaveis:
            st.info("Você não possui empreendimentos vinculados para edição. Cadastre um novo ou solicite acesso ao Master.")
        else:
            mapa_edicao = {formatar_rotulo_emp(e): e for e in empreendimentos_editaveis}
            emp_atual = mapa_edicao[st.selectbox("Selecione o Empreendimento que deseja editar:", list(mapa_edicao.keys()))]

            uf_idx = LISTA_UFS.index(emp_atual["uf"]) if emp_atual.get("uf") in LISTA_UFS else None
            mod_idx = LISTA_MODALIDADES.index(emp_atual["modalidade"]) if emp_atual.get("modalidade") in LISTA_MODALIDADES else 0
            sit_idx = LISTA_SITUACOES.index(emp_atual["situacao"]) if emp_atual.get("situacao") in LISTA_SITUACOES else 1

            repasse_atual = float(emp_atual["valor_repasse"]) if emp_atual.get("valor_repasse") is not None else 0.0
            vig_ini_atual = date.fromisoformat(emp_atual["vigencia_inicio"]) if emp_atual.get("vigencia_inicio") else date.today()
            vig_fim_atual = date.fromisoformat(emp_atual["vigencia_fim"]) if emp_atual.get("vigencia_fim") else date.today()
            lat_atual = float(emp_atual["latitude"]) if emp_atual.get("latitude") is not None else None
            lon_atual = float(emp_atual["longitude"]) if emp_atual.get("longitude") is not None else None

            with st.form(f"form_editar_emp_{emp_atual['id']}"):
                st.subheader("Atualizar Dados do Empreendimento")
                ec1, ec2, ec3, ec4 = st.columns(4)
                ed_transferegov = ec1.text_input("Nº Transferegov", value=emp_atual.get("numero_transferegov") or "")
                ed_acao = ec2.text_input("Ação", value=emp_atual.get("acao") or "")
                ed_po = ec3.text_input("PO", value=emp_atual.get("po") or "")
                ed_id_governa = ec4.text_input("Id_Governa", value=emp_atual.get("id_governa") or "")

                ed_descricao = st.text_input("Descrição do Empreendimento *", value=emp_atual.get("descricao") or "")

                eloc1, eloc2, eloc3, eloc4 = st.columns([1, 2, 2, 2])
                ed_uf = eloc1.selectbox("UF *", LISTA_UFS, index=uf_idx, placeholder="UF")
                ed_municipio = eloc2.text_input("Município *", value=emp_atual.get("municipio") or "")
                ed_modalidade = eloc3.selectbox("Modalidade *", LISTA_MODALIDADES, index=mod_idx)
                ed_situacao = eloc4.selectbox("Situação *", LISTA_SITUACOES, index=sit_idx)

                ed1, ed2, ed3, ed4, ed5 = st.columns(5)
                ed_valor_repasse = ed1.number_input("Valor de Repasse (R$)", min_value=0.0, value=repasse_atual, step=1000.0, format="%.2f")
                ed_vig_inicio = ed2.date_input("Início da Vigência", value=vig_ini_atual, format="DD/MM/YYYY")
                ed_vig_fim = ed3.date_input("Término da Vigência", value=vig_fim_atual, format="DD/MM/YYYY")
                ed_latitude = ed4.number_input("Latitude (Decimal)", value=lat_atual, format="%.6f")
                ed_longitude = ed5.number_input("Longitude (Decimal)", value=lon_atual, format="%.6f")

                if st.form_submit_button("Salvar Alterações", type="primary"):
                    if not ed_descricao.strip() or not ed_uf or not ed_municipio.strip():
                        st.warning("Preencha os campos obrigatórios: **Descrição**, **UF** e **Município**.")
                    else:
                        repasse_valido = ed_valor_repasse if ed_valor_repasse > 0 else None
                        nivel_calculado = calcular_nivel(ed_modalidade, repasse_valido)
                        dados_atualizados = {
                            "numero_transferegov": ed_transferegov.strip() or None,
                            "acao": ed_acao.strip() or None,
                            "po": ed_po.strip() or None,
                            "id_governa": ed_id_governa.strip() or None,
                            "descricao": ed_descricao.strip(),
                            "uf": ed_uf,
                            "municipio": ed_municipio.strip(),
                            "modalidade": ed_modalidade,
                            "situacao": ed_situacao,
                            "valor_repasse": repasse_valido,
                            "nivel": nivel_calculado,
                            "vigencia_inicio": ed_vig_inicio.isoformat(),
                            "vigencia_fim": ed_vig_fim.isoformat(),
                            "latitude": ed_latitude,
                            "longitude": ed_longitude,
                            "atualizado_por": usuario_email
                        }
                        supabase.table("empreendimentos").update(dados_atualizados).eq("id", emp_atual["id"]).execute()
                        st.success(f"Empreendimento atualizado com sucesso! Nível: **{nivel_calculado}**.")
                        st.rerun()

    with aba_novo_contrato:
        if not empreendimentos_editaveis:
            st.info("Você não possui empreendimentos vinculados para adicionar contratos.")
        else:
            opcoes_emp = {formatar_rotulo_emp(e): e["id"] for e in empreendimentos_editaveis}
            with st.form("form_contrato", clear_on_submit=True):
                st.subheader("Adicionar Contrato ao Instrumento")
                emp_selecionado = st.selectbox("Selecione o Empreendimento *", list(opcoes_emp.keys()))
                cc1, cc2, cc3 = st.columns(3)
                tipo_contrato = cc1.selectbox("Tipo de Contrato *", ["Execução", "Supervisão", "Gerenciamento", "Projeto", "Outro"])
                numero_contrato = cc2.text_input("Número do Contrato")
                valor_contrato = cc3.number_input("Valor do Contrato (R$) *", min_value=0.0, step=1000.0, format="%.2f")

                if st.form_submit_button("Vincular Contrato", type="primary"):
                    if valor_contrato <= 0:
                        st.warning("Informe um valor de contrato maior que zero.")
                    else:
                        supabase.table("contratos").insert({
                            "empreendimento_id": opcoes_emp[emp_selecionado],
                            "tipo_contrato": tipo_contrato,
                            "numero_contrato": numero_contrato.strip() or None,
                            "valor_contrato": valor_contrato,
                            "criado_por": usuario_email,
                            "atualizado_por": usuario_email
                        }).execute()
                        st.success("Contrato vinculado! O Valor Global do empreendimento foi atualizado.")
                        st.rerun()

    with aba_editar_contrato:
        if not empreendimentos_editaveis:
            st.info("Você não possui empreendimentos vinculados para editar contratos.")
        else:
            mapa_emp_cont = {formatar_rotulo_emp(e): e for e in empreendimentos_editaveis}
            emp_sel_cont = mapa_emp_cont[st.selectbox("1. Selecione o Empreendimento:", list(mapa_emp_cont.keys()), key="sel_emp_editar_contrato")]
            contratos_do_emp = [c for c in contratos if c["empreendimento_id"] == emp_sel_cont["id"]]

            if not contratos_do_emp:
                st.warning("Este empreendimento ainda não possui contratos vinculados.")
            else:
                mapa_contratos = {formatar_rotulo_contrato(c): c for c in contratos_do_emp}
                cont_atual = mapa_contratos[st.selectbox("2. Selecione o Contrato Vinculado para Editar:", list(mapa_contratos.keys()), key=f"sel_cont_editar_{emp_sel_cont['id']}")]

                metas_cont = supabase.table("metas").select("valor_meta").eq("contrato_id", cont_atual["id"]).execute().data or []
                soma_metas_cont = sum(float(m["valor_meta"]) for m in metas_cont)
                if soma_metas_cont > 0:
                    st.caption(f"Soma atual das metas cadastradas neste contrato: **{_fmt_moeda_local(soma_metas_cont)}**")

                tipos_contrato = ["Execução", "Supervisão", "Gerenciamento", "Projeto", "Outro"]
                tipo_atual = cont_atual.get("tipo_contrato")
                if tipo_atual and tipo_atual not in tipos_contrato:
                    tipos_contrato.append(tipo_atual)
                idx_tipo = tipos_contrato.index(tipo_atual) if tipo_atual in tipos_contrato else 0

                with st.form(f"form_editar_contrato_{cont_atual['id']}"):
                    st.subheader("Atualizar Dados do Contrato (Aditivos / Correções)")
                    ecc1, ecc2, ecc3 = st.columns(3)
                    ed_tipo_contrato = ecc1.selectbox("Tipo de Contrato *", tipos_contrato, index=idx_tipo)
                    ed_numero_contrato = ecc2.text_input("Número do Contrato", value=cont_atual.get("numero_contrato") or "")
                    ed_valor_contrato = ecc3.number_input("Valor do Contrato (R$) *", min_value=0.0, value=float(cont_atual["valor_contrato"]), step=1000.0, format="%.2f")

                    if st.form_submit_button("Salvar Alterações do Contrato", type="primary"):
                        if ed_valor_contrato <= 0:
                            st.warning("Informe um valor de contrato maior que zero.")
                        elif ed_valor_contrato < soma_metas_cont:
                            st.error(f"O valor do contrato ({_fmt_moeda_local(ed_valor_contrato)}) não pode ser inferior à soma das metas ({_fmt_moeda_local(soma_metas_cont)}).")
                        else:
                            supabase.table("contratos").update({
                                "tipo_contrato": ed_tipo_contrato,
                                "numero_contrato": ed_numero_contrato.strip() or None,
                                "valor_contrato": ed_valor_contrato,
                                "atualizado_por": usuario_email
                            }).eq("id", cont_atual["id"]).execute()
                            st.success("Contrato atualizado com sucesso!")
                            st.rerun()
else:
    renderizar_carteira_e_mapa(supabase, empreendimentos, contratos)
