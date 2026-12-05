import pandas as pd
import streamlit as st
from supabase import create_client, Client


_LABELS_PERFIL = {
    "master": "👑 Master (Administração Total)",
    "editor": "✏️ Editor (Obras Atribuídas)",
    "consulta": "👁️ Somente Consulta",
}


def renderizar_modulo_usuarios(
    supabase: Client,
    email_logado: str,
    empreendimentos: list[dict] | None = None
):
    st.title("👥 Gestão de Usuários e Permissões")
    st.caption("Área restrita ao perfil **Administrador Geral (`master`)**.")

    resp_perfis = supabase.table("perfis").select("*").order("nome").execute()
    perfis = resp_perfis.data or []

    if empreendimentos is None:
        resp_emp = (
            supabase.table("empreendimentos")
            .select("id, numero_transferegov, descricao")
            .order("descricao")
            .execute()
        )
        empreendimentos = resp_emp.data or []

    mapa_id_para_label = {
        e["id"]: f"{e.get('numero_transferegov') or 'S/Nº'} - {e['descricao']}"
        for e in empreendimentos
    }
    mapa_label_para_id = {v: k for k, v in mapa_id_para_label.items()}
    todas_opcoes_emp = list(mapa_label_para_id.keys())

    aba_lista, aba_novo, aba_permissoes = st.tabs([
        "📋 Usuários Cadastrados",
        "➕ Cadastrar Novo Usuário",
        "🔐 Gerenciar Perfis e Obras"
    ])

    with aba_lista:
        if not perfis:
            st.info("Nenhum perfil encontrado.")
        else:
            linhas_usr = []
            for p in perfis:
                perf = p.get("perfil") or "consulta"
                ids_perm = p.get("empreendimentos_permitidos") or []

                if perf == "master":
                    escopo_txt = "Todos os empreendimentos (irrestrito)"
                elif perf == "consulta":
                    escopo_txt = "Somente visualização (carteira global)"
                else:
                    nomes_obras = [mapa_id_para_label[eid] for eid in ids_perm if eid in mapa_id_para_label]
                    escopo_txt = " | ".join(nomes_obras) if nomes_obras else "Nenhuma obra vinculada (pode cadastrar novas)"

                linhas_usr.append({
                    "Nome": p.get("nome") or "-",
                    "E-mail": p.get("email") or "-",
                    "Perfil": _LABELS_PERFIL.get(perf, perf),
                    "Permissão de Edição": escopo_txt,
                })

            st.dataframe(pd.DataFrame(linhas_usr), use_container_width=True, hide_index=True)

    with aba_novo:
        with st.form("form_novo_usuario", clear_on_submit=True):
            st.subheader("Criar Acesso para Novo Membro")
            c1, c2 = st.columns(2)
            novo_nome = c1.text_input("Nome Completo *")
            novo_email = c2.text_input("E-mail Institucional / Pessoal *")

            c3, c4 = st.columns(2)
            senha_inicial = c3.text_input(
                "Senha Provisória (mínimo 6 caracteres) *",
                type="password",
                help="O usuário poderá alterá-la depois clicando em 'Esqueci minha senha' na tela de login."
            )
            novo_perfil = c4.selectbox(
                "Nível de Acesso *",
                ["consulta", "editor", "master"],
                format_func=lambda x: _LABELS_PERFIL.get(x, x)
            )

            emp_selecionados_novo = st.multiselect(
                "Empreendimentos autorizados para edição (aplicável ao perfil Editor):",
                options=todas_opcoes_emp,
                help="Perfis Master já editam toda a carteira; perfis Consulta apenas visualizam."
            )

            criar_usuario = st.form_submit_button("Cadastrar Usuário", type="primary")
            if criar_usuario:
                email_limpo = novo_email.strip().lower()
                if not novo_nome.strip() or not email_limpo or len(senha_inicial) < 6:
                    st.warning("Preencha **Nome**, **E-mail** e uma **Senha** com pelo menos 6 caracteres.")
                elif any((p.get("email") or "").lower() == email_limpo for p in perfis):
                    st.warning("Já existe um usuário cadastrado com este e-mail.")
                else:
                    try:
                        cliente_temp = create_client(
                            st.secrets["SUPABASE_URL"],
                            st.secrets["SUPABASE_KEY"]
                        )
                        cliente_temp.auth.sign_up({
                            "email": email_limpo,
                            "password": senha_inicial
                        })

                        ids_novos = (
                            [mapa_label_para_id[lbl] for lbl in emp_selecionados_novo]
                            if novo_perfil == "editor"
                            else []
                        )

                        supabase.table("perfis").insert({
                            "nome": novo_nome.strip(),
                            "email": email_limpo,
                            "perfil": novo_perfil,
                            "empreendimentos_permitidos": ids_novos
                        }).execute()

                        st.success(f"Usuário **{novo_nome.strip()}** cadastrado como **{_LABELS_PERFIL[novo_perfil]}**!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao cadastrar usuário: {e}")

    with aba_permissoes:
        if not perfis:
            st.info("Nenhum usuário cadastrado.")
        else:
            opcoes_usr = {
                f"{p['nome']} ({p['email']}) — {_LABELS_PERFIL.get(p.get('perfil'), p.get('perfil'))}": p
                for p in perfis
            }
            usr_label = st.selectbox("Selecione o Usuário:", list(opcoes_usr.keys()), key="sel_usr_gerenciar")
            usr_sel = opcoes_usr[usr_label]
            eh_proprio_master = (usr_sel.get("email") or "").lower() == email_logado.lower()

            niveis_disponiveis = ["master"] if eh_proprio_master else ["consulta", "editor", "master"]
            perfil_atual = usr_sel.get("perfil") if usr_sel.get("perfil") in niveis_disponiveis else niveis_disponiveis[0]

            ids_atuais = usr_sel.get("empreendimentos_permitidos") or []
            labels_atuais = [mapa_id_para_label[eid] for eid in ids_atuais if eid in mapa_id_para_label]

            with st.form(f"form_alterar_perfil_{usr_sel['email']}"):
                st.subheader(f"Configurar Acesso: {usr_sel['nome']}")
                if eh_proprio_master:
                    st.info("Você está visualizando o seu próprio perfil **Master** (não pode ser rebaixado por aqui).")

                perfil_dest = st.selectbox(
                    "Nível de Acesso:",
                    niveis_disponiveis,
                    index=niveis_disponiveis.index(perfil_atual),
                    format_func=lambda x: _LABELS_PERFIL.get(x, x)
                )

                emp_dest_labels = st.multiselect(
                    "Empreendimentos autorizados para edição (para perfil Editor):",
                    options=todas_opcoes_emp,
                    default=labels_atuais,
                    help="Selecione todas as obras que este editor pode alterar. Novas obras criadas por ele serão adicionadas aqui automaticamente."
                )

                salvar_perm = st.form_submit_button("Salvar Alterações de Acesso", type="primary")
                if salvar_perm:
                    ids_dest = (
                        [mapa_label_para_id[lbl] for lbl in emp_dest_labels]
                        if perfil_dest == "editor"
                        else []
                    )
                    supabase.table("perfis").update({
                        "perfil": perfil_dest,
                        "empreendimentos_permitidos": ids_dest
                    }).eq("email", usr_sel["email"]).execute()

                    st.success(f"Permissões de **{usr_sel['nome']}** atualizadas com sucesso!")
                    st.rerun()
