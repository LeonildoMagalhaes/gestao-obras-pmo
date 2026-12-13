import pandas as pd
import plotly.express as px
import streamlit as st
from supabase import Client
from regras_negocio import LISTA_UFS, LISTA_MODALIDADES, LISTA_SITUACOES


def _fmt_moeda(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def renderizar_carteira_e_mapa(
    supabase: Client,
    empreendimentos: list[dict],
    contratos: list[dict]
):
    if not empreendimentos:
        st.info("Nenhum empreendimento cadastrado ainda.")
        return

    # Evita corte com "..." nos cartões de valores na casa dos milhões
    st.markdown(
        """
        <style>
        [data-testid="stMetricValue"] {
            font-size: 1.55rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    # Busca metas e boletins para consolidar o executado na carteira
    todas_metas = supabase.table("metas").select("id, contrato_id").execute().data or []
    todos_bms = supabase.table("boletins_medicao").select("meta_id, valor_medido").execute().data or []

    mapa_meta_contrato = {m["id"]: m.get("contrato_id") for m in todas_metas}
    medido_por_contrato: dict[str, float] = {}
    for b in todos_bms:
        c_id = mapa_meta_contrato.get(b.get("meta_id"))
        if c_id:
            medido_por_contrato[c_id] = medido_por_contrato.get(c_id, 0.0) + float(b["valor_medido"])

    # Monta base consolidada por empreendimento
    linhas = []
    for emp in empreendimentos:
        contratos_emp = [c for c in contratos if c["empreendimento_id"] == emp["id"]]
        valor_global = sum(float(c["valor_contrato"]) for c in contratos_emp)
        valor_medido = sum(medido_por_contrato.get(c["id"], 0.0) for c in contratos_emp)
        valor_repasse = float(emp["valor_repasse"]) if emp.get("valor_repasse") is not None else 0.0
        perc_exec = (valor_medido / valor_global * 100) if valor_global > 0 else 0.0

        linhas.append({
            "Transferegov": emp.get("numero_transferegov") or "-",
            "UF": emp.get("uf") or "Não informado",
            "Município": emp.get("municipio") or "-",
            "Descrição": emp["descricao"],
            "Modalidade": emp.get("modalidade") or "Não informado",
            "Nível": emp.get("nivel") or "Não informado",
            "Situação": emp.get("situacao") or "Não informado",
            "Ação / PO": f"{emp.get('acao') or '-'} / {emp.get('po') or '-'}",
            "Id_Governa": emp.get("id_governa") or "-",
            "Vigência": f"{emp.get('vigencia_inicio') or '?'} a {emp.get('vigencia_fim') or '?'}",
            "Valor Repasse (R$)": valor_repasse,
            "Qtd. Contratos": len(contratos_emp),
            "Valor Global (R$)": valor_global,
            "Valor Medido (R$)": valor_medido,
            "Execução (%)": perc_exec,
            "Latitude": float(emp["latitude"]) if emp.get("latitude") is not None else None,
            "Longitude": float(emp["longitude"]) if emp.get("longitude") is not None else None
        })

    df_base = pd.DataFrame(linhas)

    # =========================================================================
    # 1. FILTROS DINÂMICOS
    # =========================================================================
    with st.expander("🔍 Filtros da Carteira", expanded=True):
        f1, f2, f3, f4 = st.columns([1, 2, 2, 1.5])

        ufs_disp = list(dict.fromkeys(LISTA_UFS + sorted(df_base["UF"].unique())))
        mods_disp = list(dict.fromkeys(LISTA_MODALIDADES + sorted(df_base["Modalidade"].unique())))
        sits_disp = list(dict.fromkeys(LISTA_SITUACOES + sorted(df_base["Situação"].unique())))
        niveis_padrao = ["Nível I", "Nível II", "Nível III", "Nível IV", "Não se aplica"]
        niveis_disp = list(dict.fromkeys(niveis_padrao + sorted(df_base["Nível"].unique())))

        sel_uf = f1.multiselect("UF", ufs_disp, placeholder="Todas")
        sel_mod = f2.multiselect("Modalidade", mods_disp, placeholder="Todas")
        sel_sit = f3.multiselect("Situação", sits_disp, placeholder="Todas")
        sel_nivel = f4.multiselect("Nível", niveis_disp, placeholder="Todos")

        busca_texto = st.text_input(
            "Busca rápida (Descrição, Município, Transferegov ou Id_Governa)",
            placeholder="Digite para filtrar..."
        )

    df_filtrado = df_base.copy()
    if sel_uf:
        df_filtrado = df_filtrado[df_filtrado["UF"].isin(sel_uf)]
    if sel_mod:
        df_filtrado = df_filtrado[df_filtrado["Modalidade"].isin(sel_mod)]
    if sel_sit:
        df_filtrado = df_filtrado[df_filtrado["Situação"].isin(sel_sit)]
    if sel_nivel:
        df_filtrado = df_filtrado[df_filtrado["Nível"].isin(sel_nivel)]
    if busca_texto.strip():
        termo = busca_texto.strip().lower()
        mask = (
            df_filtrado["Descrição"].str.lower().str.contains(termo, na=False)
            | df_filtrado["Município"].str.lower().str.contains(termo, na=False)
            | df_filtrado["Transferegov"].str.lower().str.contains(termo, na=False)
            | df_filtrado["Id_Governa"].str.lower().str.contains(termo, na=False)
        )
        df_filtrado = df_filtrado[mask]

    # =========================================================================
    # 2. INDICADORES CONSOLIDADOS (KPIs)
    # =========================================================================
    total_obras = len(df_filtrado)
    soma_repasse = df_filtrado["Valor Repasse (R$)"].sum()
    soma_global = df_filtrado["Valor Global (R$)"].sum()
    soma_medido = df_filtrado["Valor Medido (R$)"].sum()
    perc_carteira = (soma_medido / soma_global * 100) if soma_global > 0 else 0.0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Empreendimentos", f"{total_obras}")
    k2.metric("Total Repasse", _fmt_moeda(soma_repasse))
    k3.metric("Total Contratado", _fmt_moeda(soma_global))
    k4.metric("Total Medido", _fmt_moeda(soma_medido), f"{perc_carteira:.2f}% do contratado")

    st.divider()

    # =========================================================================
    # 3. MAPA DE GEOLOCALIZAÇÃO
    # =========================================================================
    st.subheader("🗺️ Mapa de Geolocalização dos Empreendimentos")
    df_geo = df_filtrado.dropna(subset=["Latitude", "Longitude"]).copy()

    if df_geo.empty:
        st.info(
            "Nenhum empreendimento filtrado possui **Latitude** e **Longitude** cadastradas. "
            "Preencha as coordenadas na aba **Editar Empreendimento** para visualizá-los no mapa."
        )
    else:
        df_geo["Repasse Fmt"] = df_geo["Valor Repasse (R$)"].apply(_fmt_moeda)
        df_geo["Contratado Fmt"] = df_geo["Valor Global (R$)"].apply(_fmt_moeda)
        df_geo["Medido Fmt"] = df_geo["Valor Medido (R$)"].apply(_fmt_moeda)
        df_geo["Execução Fmt"] = df_geo["Execução (%)"].apply(lambda x: f"{x:.2f}%")
        df_geo["Porte"] = df_geo["Valor Global (R$)"].apply(lambda v: v if v > 0 else 100000.0)

        lat_centro = float(df_geo["Latitude"].mean())
        lon_centro = float(df_geo["Longitude"].mean())
        zoom_inicial = 4 if len(df_geo) > 1 else 6

        kwargs_mapa = dict(
            data_frame=df_geo,
            lat="Latitude",
            lon="Longitude",
            color="Situação",
            size="Porte",
            size_max=22,
            hover_name="Descrição",
            hover_data={
                "Latitude": False,
                "Longitude": False,
                "Porte": False,
                "Transferegov": True,
                "UF": True,
                "Município": True,
                "Modalidade": True,
                "Nível": True,
                "Repasse Fmt": True,
                "Contratado Fmt": True,
                "Medido Fmt": True,
                "Execução Fmt": True
            },
            center={"lat": lat_centro, "lon": lon_centro},
            zoom=zoom_inicial
        )

        if hasattr(px, "scatter_map"):
            fig_mapa = px.scatter_map(**kwargs_mapa, map_style="open-street-map")
        else:
            fig_mapa = px.scatter_mapbox(**kwargs_mapa, mapbox_style="open-street-map")

        fig_mapa.update_layout(
            margin=dict(l=0, r=0, t=10, b=0),
            height=430,
            legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1)
        )
        _estilos_mapa = {
            "Mapa Limpo (Destaque)": "carto-positron",
            "Tema Escuro": "carto-darkmatter",
            "Ruas (OpenStreetMap)": "open-street-map"
        }
        _estilo_sel = st.radio("Estilo do Mapa:", list(_estilos_mapa.keys()), horizontal=True, key="radio_estilo_mapa_emp")
        _mapa_style_val = _estilos_mapa[_estilo_sel]
        if getattr(fig_mapa.layout, "mapbox", None) and fig_mapa.layout.mapbox.style:
            fig_mapa.update_layout(mapbox_style=_mapa_style_val)
        else:
            fig_mapa.update_layout(map_style=_mapa_style_val)
        _all_lat, _all_lon = [], []
        for _tr in fig_mapa.data:
            _all_lat.extend(list(_tr.lat or []))
            _all_lon.extend(list(_tr.lon or []))
            _st_nome = str(_tr.name or "").lower()
            if "exec" in _st_nome:
                _cor_pin = "#FF5722"
            elif "conclu" in _st_nome or "entreg" in _st_nome:
                _cor_pin = "#00C853"
            elif "paralis" in _st_nome or "suspen" in _st_nome:
                _cor_pin = "#D50000"
            elif "licit" in _st_nome or "planej" in _st_nome or "proj" in _st_nome:
                _cor_pin = "#AA00FF"
            else:
                _cor_pin = "#FF9100"
            _tr.update(marker=dict(size=16, opacity=1.0, color=_cor_pin))
        if _all_lat:
            _halo_cls = type(fig_mapa.data[0])
            _halo_tr = _halo_cls(
                lat=_all_lat, lon=_all_lon, mode="markers",
                marker=dict(size=22, color="#FFFFFF", opacity=0.95),
                hoverinfo="skip", showlegend=False
            )
            _traces_orig = [_t.to_plotly_json() for _t in fig_mapa.data]
            fig_mapa.data = ()
            fig_mapa.add_traces([_halo_tr] + _traces_orig)
        st.plotly_chart(fig_mapa, use_container_width=True)
        st.caption(f"Exibindo **{len(df_geo)}** de **{total_obras}** empreendimento(s) com coordenadas geográficas.")

    st.divider()

    # =========================================================================
    # 4. TABELA DETALHADA E EXPORTAÇÃO
    # =========================================================================
    col_t1, col_t2 = st.columns([3, 1])
    col_t1.subheader("📋 Detalhamento da Carteira")

    df_exibicao = df_filtrado.drop(columns=["Latitude", "Longitude"])
    csv_dados = df_exibicao.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
    col_t2.download_button(
        label="📥 Exportar CSV (Excel)",
        data=csv_dados,
        file_name="carteira_empreendimentos_pmo.csv",
        mime="text/csv",
        use_container_width=True
    )

    st.dataframe(
        df_exibicao,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Valor Repasse (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            "Valor Global (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            "Valor Medido (R$)": st.column_config.NumberColumn(format="R$ %.2f"),
            "Execução (%)": st.column_config.NumberColumn(format="%.2f%%")
        }
    )
