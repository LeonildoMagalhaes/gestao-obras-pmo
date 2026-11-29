import pandas as pd
import streamlit as st
from supabase import create_client, Client


def renderizar_modulo_usuarios(supabase: Client, email_logado: str):
    st.title("👥 Gestão de Usuários e Permissões")
    st.caption("Área restrita a usuários com perfil **Edição Completa (`editor`)**.")

    resp_perfis = supabase.table("perfis").select("*").order("nome").execute()
    perfis = resp_perfis.data or []

    aba_lista, aba_novo, aba_permissoes = st.tabs([
        "📋 Usuários Cadastrados",
        "➕ Cadastrar Novo Usuário",
        "🔐 Alterar Perfil de Acesso"
    ])

    with aba_lista:
        if not perfis:
            st.info("Nenhum perfil encontrado.")
        else:
            df_usuarios = pd.DataFrame([
                {
                    "Nome": p.get("nome") or "-",
                    "E-mail": p.get("email") or "-",
                    "Perfil": "✏️ Edição Completa (editor)" if p.get("perfil") == "editor" else "👁️ Somente Consulta (consulta)"
                }
                for p in perfis
            ])
            st.dataframe(df_usuarios, use_container_width=True, hide_index=True)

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
                ["consulta", "editor"],
                format_func=lambda x: "👁️ Somente Consulta (consulta)" if x == "consulta" else "✏️ Edição Completa (editor)"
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
                        # Cliente temporário isolado para não derrubar a sessão do administrador atual
                        cliente_temp = create_client(
                            st.secrets["SUPABASE_URL"],
                            st.secrets["SUPABASE_KEY"]
                        )
                        cliente_temp.auth.sign_up({
                            "email": email_limpo,
                            "password": senha_inicial
                        })

                        supabase.table("perfis").insert({
                            "nome": novo_nome.strip(),
                            "email": email_limpo,
                            "perfil": novo_perfil
                        }).execute()

                        st.success(f"Usuário **{novo_nome.strip()}** cadastrado com perfil **{novo_perfil}**!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao cadastrar usuário: {e}")

    with aba_permissoes:
        outros_perfis = [p for p in perfis if (p.get("email") or "").lower() != email_logado.lower()]
        if not outros_perfis:
            st.info("Não há outros usuários cadastrados para alterar permissões.")
        else:
            opcoes_usr = {f"{p['nome']} ({p['email']}) — Atual: {p['perfil']}": p for p in outros_perfis}
            with st.form("form_alterar_perfil"):
                st.subheader("Promover ou Restringir Acesso")
                usr_label = st.selectbox("Selecione o Usuário:", list(opcoes_usr.keys()))
                usr_sel = opcoes_usr[usr_label]

                idx_atual = 1 if usr_sel.get("perfil") == "editor" else 0
                perfil_dest = st.selectbox(
                    "Novo Perfil:",
                    ["consulta", "editor"],
                    index=idx_atual,
                    format_func=lambda x: "👁️ Somente Consulta (consulta)" if x == "consulta" else "✏️ Edição Completa (editor)"
                )

                salvar_perm = st.form_submit_button("Atualizar Permissão", type="primary")
                if salvar_perm:
                    supabase.table("perfis").update({"perfil": perfil_dest}).eq("email", usr_sel["email"]).execute()
                    st.success(f"Perfil de **{usr_sel['nome']}** atualizado para **{perfil_dest}**.")
                    st.rerun()
