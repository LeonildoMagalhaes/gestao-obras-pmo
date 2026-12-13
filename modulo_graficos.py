from datetime import date, timedelta
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from supabase import Client


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _distribuir_por_ano(ini: date, fim: date, valor: float) -> dict[int, float]:
    if fim < ini:
        fim = ini
    total_dias = (fim - ini).days + 1
    por_ano: dict[int, float] = {}
    for ano in range(ini.year, fim.year + 1):
        inicio_ano = max(ini, date(ano, 1, 1))
        fim_ano = min(fim, date(ano, 12, 31))
        dias_no_ano = (fim_ano - inicio_ano).days + 1
        if dias_no_ano > 0:
            por_ano[ano] = valor * (dias_no_ano / total_dias)
    return por_ano


def _obter_distribuicao_item(item: dict, campo_valor: str) -> tuple[dict[int, float], bool]:
    ini = date.fromisoformat(item["data_inicio"])
    fim = date.fromisoformat(item["data_fim"])
    valor = float(item[campo_valor])
    dist_salva = item.get("distribuicao_anual")

    if isinstance(dist_salva, dict) and len(dist_salva) > 0:
        por_ano = {int(k): float(v) for k, v in dist_salva.items()}
        for ano in range(ini.year, fim.year + 1):
            por_ano.setdefault(ano, 0.0)
        return por_ano, True

    return _distribuir_por_ano(ini, fim, valor), False


def renderizar_modulo_graficos(supabase, empreendimentos, contratos, perfil_usuario="consulta", empreendimentos_permitidos=None, usuario_email=""):
    st.title("📈 Curva S & Cronograma (Gantt)")

    if not empreendimentos:
        st.info("Cadastre primeiro um empreendimento na aba **Empreendimentos & Contratos**.")
        return

    # 1. Seleção do Empreendimento
    opcoes_emp = {
        f"{e.get('numero_transferegov') or 'Sem Transferegov'} - {e['descricao']}": e
        for e in empreendimentos
    }
    emp_label = st.selectbox("Selecione o Empreendimento:", list(opcoes_emp.keys()))
    emp_atual = opcoes_emp[emp_label]

    contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp_atual["id"]]
    if not contratos_emp:
        st.warning("Este empreendimento ainda não possui contratos vinculados.")
        return

    # Carrega metas, submetas e boletins
    todas_metas = supabase.table("metas").select("*").order("codigo_meta").execute().data or []
    todas_submetas = supabase.table("submetas").select("*").order("codigo_submeta").execute().data or []
    todos_bms = supabase.table("boletins_medicao").select("*").order("periodo_fim").execute().data or []

    ids_contratos_emp = {c["id"] for c in contratos_emp}
    metas_emp = [m for m in todas_metas if m.get("contrato_id") in ids_contratos_emp]

    if not metas_emp:
        st.info("Cadastre Metas e Submetas na aba **Metas, Submetas & Medições** para visualizar os gráficos.")
        return

    ids_metas_emp = {m["id"] for m in metas_emp}
    submetas_emp = [s for s in todas_submetas if s.get("meta_id") in ids_metas_emp]
    bms_emp = [b for b in todos_bms if b.get("meta_id") in ids_metas_emp]

    # Indicadores de topo
    total_contratado = sum(float(c["valor_contrato"]) for c in contratos_emp)
    total_planejado = sum(float(m["valor_meta"]) for m in metas_emp)
    total_medido = sum(float(b["valor_medido"]) for b in bms_emp)
    perc_exec = (total_medido / total_planejado * 100) if total_planejado > 0 else 0.0

    k1, k2, k3 = st.columns(3)
    k1.metric("Valor Contratado", _fmt_moeda(total_contratado))
    k2.metric("Linha de Base (Metas)", _fmt_moeda(total_planejado))
    k3.metric("Execução Acumulada", _fmt_moeda(total_medido), f"{perc_exec:.2f}% da linha de base")

    # Prepara estrutura hierárquica e distribuições anuais (editadas ou lineares)
    estrutura_metas = []
    itens_folha_planejados = []
    itens_editaveis = []
    anos_presentes: set[int] = set()
    totais_obra_por_ano: dict[int, float] = {}

    for m in metas_emp:
        ini_m = date.fromisoformat(m["data_inicio"])
        fim_m = date.fromisoformat(m["data_fim"])
        val_m = float(m["valor_meta"])
        cod_m = m.get("codigo_meta") or "M"
        rotulo_m = f"[{cod_m}] {m['descricao']}"

        subs_m = [s for s in submetas_emp if s.get("meta_id") == m["id"]]
        sub_registros = []
        por_ano_m: dict[int, float] = {}

        if subs_m:
            for s in subs_m:
                ini_s = date.fromisoformat(s["data_inicio"])
                fim_s = date.fromisoformat(s["data_fim"])
                val_s = float(s["valor_submeta"])
                cod_s = s.get("codigo_submeta") or "S"
                rotulo_s = f"[{cod_m} ↳ {cod_s}] {s['descricao']}"

                por_ano_s, custom_s = _obter_distribuicao_item(s, "valor_submeta")
                for ano, v_ano in por_ano_s.items():
                    por_ano_m[ano] = por_ano_m.get(ano, 0.0) + v_ano

                sub_registros.append({
                    "dados": s,
                    "inicio": ini_s,
                    "fim": fim_s,
                    "valor": val_s,
                    "por_ano": por_ano_s,
                    "custom": custom_s
                })
                itens_folha_planejados.append({
                    "inicio": ini_s,
                    "fim": fim_s,
                    "valor": val_s,
                    "por_ano": por_ano_s
                })
                itens_editaveis.append({
                    "tipo": "submeta",
                    "id": s["id"],
                    "rotulo": rotulo_s,
                    "periodo": f"{ini_s.strftime('%d/%m/%Y')} a {fim_s.strftime('%d/%m/%Y')}",
                    "valor": val_s,
                    "por_ano": por_ano_s,
                    "custom": custom_s
                })
        else:
            por_ano_m, custom_m = _obter_distribuicao_item(m, "valor_meta")
            itens_folha_planejados.append({
                "inicio": ini_m,
                "fim": fim_m,
                "valor": val_m,
                "por_ano": por_ano_m
            })
            itens_editaveis.append({
                "tipo": "meta",
                "id": m["id"],
                "rotulo": rotulo_m,
                "periodo": f"{ini_m.strftime('%d/%m/%Y')} a {fim_m.strftime('%d/%m/%Y')}",
                "valor": val_m,
                "por_ano": por_ano_m,
                "custom": custom_m
            })

        for ano, v_ano in por_ano_m.items():
            anos_presentes.add(ano)
            totais_obra_por_ano[ano] = totais_obra_por_ano.get(ano, 0.0) + v_ano

        estrutura_metas.append({
            "dados": m,
            "inicio": ini_m,
            "fim": fim_m,
            "valor": val_m,
            "por_ano": por_ano_m,
            "submetas": sub_registros
        })

    anos_ordenados = sorted(anos_presentes)

    st.divider()

    # =========================================================================
    # SEÇÃO 1: CURVA S (SINCRONIZADA COM O CRONOGRAMA ANUAL)
    # =========================================================================
    st.subheader("1. Curva S — Evolução Físico-Financeira")
    modo_curva = st.radio(
        "Unidade de visualização:",
        ["Percentual Acumulado (%)", "Valores Financeiros (R$)"],
        horizontal=True
    )

    registros_plan = []
    for item in itens_folha_planejados:
        ini, fim = item["inicio"], item["fim"]
        for ano, val_ano in item["por_ano"].items():
            if val_ano <= 0:
                continue
            ini_ano = max(ini, date(ano, 1, 1))
            fim_ano = min(fim, date(ano, 12, 31))
            if fim_ano < ini_ano:
                ini_ano, fim_ano = ini, fim
            dias_ano = max((fim_ano - ini_ano).days + 1, 1)
            valor_diario = val_ano / dias_ano
            for d in range(dias_ano):
                dia_corrente = ini_ano + timedelta(days=d)
                registros_plan.append({
                    "mes": dia_corrente.strftime("%Y-%m"),
                    "planejado_mes": valor_diario
                })

    df_plan = (
        pd.DataFrame(registros_plan).groupby("mes", as_index=False)["planejado_mes"].sum()
        if registros_plan else pd.DataFrame(columns=["mes", "planejado_mes"])
    )

    registros_real = [
        {
            "mes": date.fromisoformat(b["periodo_fim"]).strftime("%Y-%m"),
            "realizado_mes": float(b["valor_medido"])
        }
        for b in bms_emp
    ]

    df_real = (
        pd.DataFrame(registros_real).groupby("mes", as_index=False)["realizado_mes"].sum()
        if registros_real else pd.DataFrame(columns=["mes", "realizado_mes"])
    )

    df_curva = (
        pd.merge(df_plan, df_real, on="mes", how="outer")
        .fillna(0.0)
        .sort_values("mes")
        .reset_index(drop=True)
    )

    base_calculo = total_planejado if total_planejado > 0 else 1.0
    df_curva["plan_acum_rs"] = df_curva["planejado_mes"].cumsum()
    df_curva["plan_acum_perc"] = (df_curva["plan_acum_rs"] / base_calculo) * 100

    if registros_real:
        ultimo_mes_bm = max(r["mes"] for r in registros_real)
        real_acum_rs = df_curva["realizado_mes"].cumsum()
        df_curva["real_acum_rs"] = [
            val if m <= ultimo_mes_bm else None
            for m, val in zip(df_curva["mes"], real_acum_rs)
        ]
        df_curva["real_acum_perc"] = [
            (val / base_calculo) * 100 if val is not None else None
            for val in df_curva["real_acum_rs"]
        ]
    else:
        df_curva["real_acum_rs"] = None
        df_curva["real_acum_perc"] = None

    fig_curva = go.Figure()

    if modo_curva == "Percentual Acumulado (%)":
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["plan_acum_perc"],
            mode="lines+markers",
            name="Planejado Acumulado (%)",
            line=dict(color="#1f77b4", width=3),
            hovertemplate="Mês: %{x}<br>Planejado: %{y:.2f}%<extra></extra>"
        ))
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["real_acum_perc"],
            mode="lines+markers",
            name="Realizado Acumulado (%)",
            line=dict(color="#2ca02c", width=3),
            hovertemplate="Mês: %{x}<br>Realizado: %{y:.2f}%<extra></extra>"
        ))
        fig_curva.update_yaxes(title_text="Avanço Acumulado (%)", ticksuffix="%", rangemode="tozero")
    else:
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["plan_acum_rs"],
            mode="lines+markers",
            name="Planejado Acumulado (R$)",
            line=dict(color="#1f77b4", width=3),
            hovertemplate="Mês: %{x}<br>Planejado: R$ %{y:,.2f}<extra></extra>"
        ))
        fig_curva.add_trace(go.Scatter(
            x=df_curva["mes"],
            y=df_curva["real_acum_rs"],
            mode="lines+markers",
            name="Realizado Acumulado (R$)",
            line=dict(color="#2ca02c", width=3),
            hovertemplate="Mês: %{x}<br>Realizado: R$ %{y:,.2f}<extra></extra>"
        ))
        fig_curva.update_yaxes(title_text="Valor Acumulado (R$)", tickprefix="R$ ", rangemode="tozero")

    fig_curva.update_layout(
        xaxis_title="Competência (Ano-Mês)",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=20, r=20, t=40, b=20),
        height=420
    )
    st.plotly_chart(fig_curva, use_container_width=True)

    with st.expander("📋 Ver Tabela Mensal da Curva S"):
        df_tabela = df_curva.copy()
        df_tabela.columns = [
            "Competência",
            "Planejado Mês (R$)",
            "Realizado Mês (R$)",
            "Planejado Acum. (R$)",
            "Planejado Acum. (%)",
            "Realizado Acum. (R$)",
            "Realizado Acum. (%)"
        ]
        st.dataframe(
            df_tabela,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Planejado Mês (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Realizado Mês (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Planejado Acum. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Planejado Acum. (%)": st.column_config.NumberColumn(format="%.2f%%"),
                "Realizado Acum. (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
                "Realizado Acum. (%)": st.column_config.NumberColumn(format="%.2f%%")
            }
        )

    st.divider()

    # =========================================================================
    # SEÇÃO 2: CRONOGRAMA DE GANTT PLURIANUAL (METAS E SUBMETAS)
    # =========================================================================
    st.subheader("2. Cronograma Físico-Financeiro (Gantt Plurianual)")

    linhas_gantt = []
    for item_m in estrutura_metas:
        m = item_m["dados"]
        ini_m, fim_m, val_m = item_m["inicio"], item_m["fim"], item_m["valor"]
        por_ano_m = item_m["por_ano"]

        bms_m = [b for b in bms_emp if b.get("meta_id") == m["id"]]
        medido_m = sum(float(b["valor_medido"]) for b in bms_m)
        perc_m = (medido_m / val_m * 100) if val_m > 0 else 0.0
        fim_m_vis = fim_m + timedelta(days=1) if fim_m == ini_m else fim_m

        resumo_anual_m = " | ".join(
            f"{ano}: {_fmt_moeda(por_ano_m.get(ano, 0.0))}" for ano in anos_ordenados if por_ano_m.get(ano, 0.0) > 0
        ) or "-"

        cod_m = m.get("codigo_meta") or "M"
        linhas_gantt.append({
            "Atividade": f"🎯 [{cod_m}] {m['descricao']}",
            "Início": ini_m.isoformat(),
            "Término": fim_m_vis.isoformat(),
            "Data Início": ini_m.strftime("%d/%m/%Y"),
            "Data Término": fim_m.strftime("%d/%m/%Y"),
            "Tipo": "Meta",
            "Valor Planejado": _fmt_moeda(val_m),
            "Valor Medido": _fmt_moeda(medido_m),
            "Execução": f"{perc_m:.2f}%",
            "Previsão Anual": resumo_anual_m,
            "_val_total": val_m,
            "_por_ano": por_ano_m
        })

        for item_s in item_m["submetas"]:
            s = item_s["dados"]
            ini_s, fim_s, val_s = item_s["inicio"], item_s["fim"], item_s["valor"]
            por_ano_s = item_s["por_ano"]

            bms_s = [b for b in bms_emp if b.get("submeta_id") == s["id"]]
            medido_s = sum(float(b["valor_medido"]) for b in bms_s)
            perc_s = (medido_s / val_s * 100) if val_s > 0 else 0.0
            fim_s_vis = fim_s + timedelta(days=1) if fim_s == ini_s else fim_s

            resumo_anual_s = " | ".join(
                f"{ano}: {_fmt_moeda(por_ano_s.get(ano, 0.0))}" for ano in anos_ordenados if por_ano_s.get(ano, 0.0) > 0
            ) or "-"

            cod_s = s.get("codigo_submeta") or "S"
            linhas_gantt.append({
                "Atividade": f"   ↳ [{cod_s}] {s['descricao']}",
                "Início": ini_s.isoformat(),
                "Término": fim_s_vis.isoformat(),
                "Data Início": ini_s.strftime("%d/%m/%Y"),
                "Data Término": fim_s.strftime("%d/%m/%Y"),
                "Tipo": "Submeta",
                "Valor Planejado": _fmt_moeda(val_s),
                "Valor Medido": _fmt_moeda(medido_s),
                "Execução": f"{perc_s:.2f}%",
                "Previsão Anual": resumo_anual_s,
                "_val_total": val_s,
                "_por_ano": por_ano_s
            })

    df_gantt = pd.DataFrame(linhas_gantt)
    altura_gantt = max(350, len(df_gantt) * 48 + 100)

    fig_gantt = px.timeline(
        df_gantt,
        x_start="Início",
        x_end="Término",
        y="Atividade",
        color="Tipo",
        text="Execução",
        color_discrete_map={"Meta": "#0d47a1", "Submeta": "#42a5f5"},
        hover_data={
            "Início": False,
            "Término": False,
            "_val_total": False,
            "_por_ano": False,
            "Tipo": True,
            "Data Início": True,
            "Data Término": True,
            "Valor Planejado": True,
            "Valor Medido": True,
            "Execução": True,
            "Previsão Anual": True
        }
    )
    fig_gantt.update_yaxes(autorange="reversed", title_text="")
    fig_gantt.update_xaxes(title_text="Linha do Tempo")
    fig_gantt.update_traces(textposition="outside")
    fig_gantt.update_layout(
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=20, r=40, t=40, b=20),
        height=altura_gantt
    )
    st.plotly_chart(fig_gantt, use_container_width=True)

    # Quadro Resumo Plurianual
    if anos_ordenados:
        st.markdown("#### 📅 Quadro de Previsão Financeira Anual (Planejamento Plurianual)")
        cols_anos = st.columns(len(anos_ordenados))
        for idx, ano in enumerate(anos_ordenados):
            val_ano = totais_obra_por_ano.get(ano, 0.0)
            perc_ano = (val_ano / total_planejado * 100) if total_planejado > 0 else 0.0
            cols_anos[idx].metric(
                f"Previsto {ano}",
                _fmt_moeda(val_ano),
                f"{perc_ano:.1f}% do total"
            )

        linhas_plurianual = []
        for item in linhas_gantt:
            linha_p = {
                "Atividade": item["Atividade"],
                "Período": f"{item['Data Início']} a {item['Data Término']}",
                "Total Planejado (R$)": item["_val_total"]
            }
            for ano in anos_ordenados:
                linha_p[f"{ano} (R$)"] = item["_por_ano"].get(ano, 0.0)
            linhas_plurianual.append(linha_p)

        linha_total = {
            "Atividade": "TOTAL GERAL DA OBRA (METAS)",
            "Período": "-",
            "Total Planejado (R$)": total_planejado
        }
        for ano in anos_ordenados:
            linha_total[f"{ano} (R$)"] = totais_obra_por_ano.get(ano, 0.0)
        linhas_plurianual.append(linha_total)

        df_plurianual = pd.DataFrame(linhas_plurianual)
        config_cols_pluri = {
            "Total Planejado (R$)": st.column_config.NumberColumn(format="R$ %.2f")
        }
        for ano in anos_ordenados:
            config_cols_pluri[f"{ano} (R$)"] = st.column_config.NumberColumn(format="R$ %.2f")

        st.dataframe(
            df_plurianual,
            use_container_width=True,
            hide_index=True,
            column_config=config_cols_pluri
        )

        # =====================================================================
        # SEÇÃO 3: EDIÇÃO DOS VALORES ANUAIS (CRONOGRAMA DA PROPOSTA VENCEDORA)
        # =====================================================================
        _emp_obj = locals().get("emp_atual") or locals().get("emp_sel") or {}
        _set_perm = set(empreendimentos_permitidos or [])
        eh_editor = (perfil_usuario == "master") or (
            perfil_usuario == "editor" and _emp_obj.get("id") in _set_perm
        )
        if eh_editor and itens_editaveis:
            with st.expander("✏️ Ajustar Valores Anuais (Cronograma Físico-Financeiro da Proposta Vencedora)", expanded=False):
                st.caption(
                    "Edite diretamente as colunas de cada ano para refletir os desembolsos exatos da proposta vencedora. "
                    "A soma dos anos de cada linha deve coincidir com o **Total Planejado (R$)**."
                )

                linhas_editor = []
                for it in itens_editaveis:
                    row_ed = {
                        "Item": it["rotulo"],
                        "Período": it["periodo"],
                        "Total Planejado (R$)": round(it["valor"], 2)
                    }
                    for ano in anos_ordenados:
                        row_ed[f"{ano} (R$)"] = round(it["por_ano"].get(ano, 0.0), 2)
                    linhas_editor.append(row_ed)

                df_editor = pd.DataFrame(linhas_editor)
                col_cfg_editor = {
                    "Item": st.column_config.TextColumn(disabled=True),
                    "Período": st.column_config.TextColumn(disabled=True),
                    "Total Planejado (R$)": st.column_config.NumberColumn(format="R$ %.2f", disabled=True)
                }
                for ano in anos_ordenados:
                    col_cfg_editor[f"{ano} (R$)"] = st.column_config.NumberColumn(
                        format="%.2f",
                        min_value=0.0,
                        step=100.0
                    )

                df_editado = st.data_editor(
                    df_editor,
                    use_container_width=True,
                    hide_index=True,
                    column_config=col_cfg_editor,
                    key=f"editor_plurianual_{emp_atual['id']}"
                )

                col_b1, col_b2 = st.columns([2, 1])
                if col_b1.button("💾 Salvar Valores da Proposta Vencedora", type="primary", use_container_width=True):
                    erros_validacao = []
                    updates_metas = []
                    updates_submetas = []

                    for idx, row in df_editado.iterrows():
                        info = itens_editaveis[idx]
                        esperado = info["valor"]
                        dist_nova = {}
                        soma_linha = 0.0

                        for ano in anos_ordenados:
                            val_raw = row[f"{ano} (R$)"]
                            v = float(val_raw) if pd.notna(val_raw) else 0.0
                            dist_nova[str(ano)] = round(v, 2)
                            soma_linha += v

                        if abs(soma_linha - esperado) > 0.05:
                            diff = soma_linha - esperado
                            erros_validacao.append(
                                f"**{info['rotulo']}**: soma anual ({_fmt_moeda(soma_linha)}) "
                                f"difere do Total Planejado ({_fmt_moeda(esperado)}) em {_fmt_moeda(diff)}."
                            )
                        else:
                            if info["tipo"] == "meta":
                                updates_metas.append((info["id"], dist_nova))
                            else:
                                updates_submetas.append((info["id"], dist_nova))

                    if erros_validacao:
                        for err in erros_validacao:
                            st.error(err)
                    else:
                        try:
                            for m_id, dist_json in updates_metas:
                                supabase.table("metas").update({"distribuicao_anual": dist_json}).eq("id", m_id).execute()
                            for s_id, dist_json in updates_submetas:
                                supabase.table("submetas").update({"distribuicao_anual": dist_json}).eq("id", s_id).execute()
                            st.success("Cronograma plurianual da proposta vencedora salvo! Gantt e Curva S atualizados.")
                            st.rerun()
                        except Exception as e:
                            st.error(
                                f"Erro ao salvar no banco. Verifique se executou o comando SQL de criação da coluna "
                                f"`distribuicao_anual` no Supabase. Detalhe: {e}"
                            )

                if col_b2.button("🔄 Restaurar Rateio Linear", use_container_width=True):
                    try:
                        for it in itens_editaveis:
                            if it["tipo"] == "meta":
                                supabase.table("metas").update({"distribuicao_anual": None}).eq("id", it["id"]).execute()
                            else:
                                supabase.table("submetas").update({"distribuicao_anual": None}).eq("id", it["id"]).execute()
                        st.success("Rateio linear automático restaurado.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao restaurar: {e}")
