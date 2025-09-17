# Arquivo: dashboard/app.py (VERSÃO FINAL - Ranking + Controles de Tempo)

import dash
from dash import dcc, html, dash_table
import dash_bootstrap_components as dbc
from dash.dependencies import Input, Output, State
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
import os
import time
import redis
import json

# Lista de moedas a serem monitoradas
SYMBOLS_TO_MONITOR = os.getenv('CRYPTO_SYMBOLS', 'BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,AVAXUSDT').split(',')

try:
    redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
    redis_client.ping()
    print("Dashboard conectado ao Redis com sucesso.")
except redis.exceptions.ConnectionError as e:
    print(f"Dashboard não conseguiu conectar ao Redis: {e}")
    redis_client = None

app = dash.Dash(__name__, external_stylesheets=[dbc.themes.CYBORG])
server = app.server

# --- REINTEGRADO: Botões de Controle de Período ---
time_controls = html.Div([
    dbc.ButtonGroup([
        dbc.Button("1H", id="btn-1h", n_clicks=0, className="mx-1"),
        dbc.Button("6H", id="btn-6h", n_clicks=0, className="mx-1"),
        dbc.Button("12H", id="btn-12h", n_clicks=0, className="mx-1"),
        dbc.Button("24H", id="btn-24h", n_clicks=0, className="mx-1"),
    ])
], className="d-flex justify-content-center my-4")

# Layout do Dashboard
app.layout = dbc.Container([
    dcc.Interval(id='interval-component', interval=5*1000, n_intervals=0),
    dcc.Store(id='selected-symbol-store', data=SYMBOLS_TO_MONITOR[0]),
    dcc.Store(id='selected-timespan-store', data=3600), # <-- REINTEGRADO: Armazena o período (padrão 1H)
    
    dbc.Row(dbc.Col(html.H1("Rankeador Inteligente de Cripto (Live)", className="text-center text-primary my-4"))),
    
    dbc.Row(dbc.Col(
        dash_table.DataTable(
            id='ranking-table',
            columns=[
                {'name': 'Rank', 'id': 'rank'}, {'name': 'Símbolo', 'id': 'symbol'},
                {'name': 'Preço (USDT)', 'id': 'price', 'type': 'numeric', 'format': {'specifier': ',.2f'}},
                {'name': 'WPSI Score', 'id': 'wpsi', 'type': 'numeric', 'format': {'specifier': '.4f'}},
            ],
            style_cell={'textAlign': 'left', 'backgroundColor': '#222', 'color': 'white'},
            style_header={'backgroundColor': '#0074D9', 'fontWeight': 'bold'},
            style_data_conditional=[
                {'if': {'column_id': 'wpsi', 'filter_query': '{wpsi} > 0'}, 'color': '#2ECC40'},
                {'if': {'column_id': 'wpsi', 'filter_query': '{wpsi} < 0'}, 'color': '#FF4136'},
            ],
            row_selectable='single', selected_rows=[0],
        ),
        width=12, className="mb-4"
    )),
    
    time_controls, # <-- REINTEGRADO: Adiciona os botões ao layout
    
    dbc.Row([
        dbc.Col(dcc.Graph(id='price-wpsi-chart'), width=8),
        dbc.Col(dcc.Graph(id='wpsi-decomposition-chart'), width=4)
    ])
], fluid=True)

# Callback para atualizar a tabela de ranking
@app.callback(Output('ranking-table', 'data'), Input('interval-component', 'n_intervals'))
def update_ranking_table(n):
    if not redis_client: return []
    ranking_data = []
    for symbol in SYMBOLS_TO_MONITOR:
        json_data = redis_client.get(f"crypto_data:{symbol}")
        if json_data:
            data = json.loads(json_data)
            ranking_data.append(data)
    if not ranking_data: return []
    df = pd.DataFrame(ranking_data).sort_values(by='wpsi', ascending=False).reset_index(drop=True)
    if 'components' in df.columns: df = df.drop(columns=['components'])
    df['rank'] = df.index + 1
    return df.to_dict('records')

# Callback para atualizar o símbolo selecionado
@app.callback(Output('selected-symbol-store', 'data'), Input('ranking-table', 'selected_rows'), State('ranking-table', 'data'))
def store_selected_symbol(selected_rows, table_data):
    if selected_rows and table_data:
        return table_data[selected_rows[0]]['symbol']
    return dash.no_update

# --- REINTEGRADO: Callback para atualizar o período selecionado ---
@app.callback(
    Output('selected-timespan-store', 'data'),
    [Input('btn-1h', 'n_clicks'), Input('btn-6h', 'n_clicks'), Input('btn-12h', 'n_clicks'), Input('btn-24h', 'n_clicks')]
)
def update_timespan(n1, n6, n12, n24):
    ctx = dash.callback_context
    if not ctx.triggered: return 3600
    button_id = ctx.triggered[0]['prop_id'].split('.')[0]
    if button_id == 'btn-24h': return 24 * 3600
    if button_id == 'btn-12h': return 12 * 3600
    if button_id == 'btn-6h': return 6 * 3600
    return 3600

# Callback principal para atualizar os gráficos
@app.callback(
    [Output('price-wpsi-chart', 'figure'), Output('wpsi-decomposition-chart', 'figure')],
    [Input('interval-component', 'n_intervals'),
     Input('selected-symbol-store', 'data'),
     Input('selected-timespan-store', 'data')] # <-- REINTEGRADO: Usa o período da loja
)
def update_live_charts(n, selected_symbol, timespan_seconds):
    if not redis_client or not selected_symbol:
        fig = go.Figure().update_layout(title_text="Selecione uma moeda na tabela", template="plotly_dark")
        return fig, fig

    # Pega um número maior de pontos para permitir o zoom out
    history_data = redis_client.lrange(f"crypto_history:{selected_symbol}", 0, 49999) 
    
    if not history_data:
        fig = go.Figure().update_layout(title_text=f"Aguardando dados para {selected_symbol}...", template="plotly_dark")
        return fig, fig

    history_list = [json.loads(item) for item in history_data]
    df_history = pd.DataFrame(history_list).sort_values(by="timestamp", ascending=False)
    
    now = time.time()
    df_filtered = df_history[df_history['timestamp'] > (now - timespan_seconds)]
    
    if df_filtered.empty:
        fig = go.Figure().update_layout(title_text=f"Sem dados para o período selecionado...", template="plotly_dark")
        return fig, fig

    latest_indicators = df_filtered.iloc[0]
    base_price = df_filtered['price'].iloc[-1]
    df_filtered['price_norm'] = ((df_filtered['price'] / base_price) - 1) * 100

    fig1 = make_subplots(specs=[[{"secondary_y": True}]])
    fig1.add_trace(go.Scatter(x=df_filtered['timestamp'], y=df_filtered['price_norm'], name="Preço (%)", line=dict(color='#7FDBFF')), secondary_y=False)
    fig1.add_trace(go.Scatter(x=df_filtered['timestamp'], y=df_filtered['wpsi'], name="WPSI", line=dict(color='#F0AD4E')), secondary_y=True)
    fig1.update_layout(title_text=f"<b>Variação de Preço (%) vs. WPSI - {selected_symbol}</b>", template="plotly_dark")
    fig1.update_yaxes(title_text="Variação de Preço (%)", secondary_y=False, tickformat='.3f')
    fig1.update_yaxes(title_text="WPSI Score", secondary_y=True, range=[-1, 1])

    components = latest_indicators.get('components', {})
    fig2 = go.Figure(go.Bar(x=[components.get('wfp',0), components.get('obi',0), components.get('sss',0)], y=['Fluxo de Baleias (WFP)', 'Livro de Ofertas (OBI)', 'Sentimento (SSS)'], orientation='h', marker_color=['#FF4136', '#2ECC40', '#0074D9']))
    fig2.update_layout(title_text=f"<b>Componentes WPSI (Agora) - {selected_symbol}</b>", template="plotly_dark", xaxis_range=[-1,1])
    
    return fig1, fig2

if __name__ == '__main__':
    app.run(debug=True)
