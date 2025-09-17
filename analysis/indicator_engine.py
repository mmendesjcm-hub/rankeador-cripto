# Arquivo: analysis/indicator_engine.py (VERSÃO 5 - Com WFP v2)

import time
import logging
import pandas as pd
import numpy as np
from queue import Queue
from collections import deque
import redis
import json

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

class SymbolProcessor:
    def __init__(self, symbol):
        self.symbol = symbol
        self.trades = deque(maxlen=1000)
        self.depth = {}
        self.obi_history = deque(maxlen=200)
        self.wfp_history = deque(maxlen=200) # <-- Reutilizamos o histórico para normalização
        self.sss_history = deque(maxlen=200)

    def _calculate_obi(self):
        if not self.depth or 'bids' not in self.depth or 'asks' not in self.depth: return 0
        # Usa apenas os 5 primeiros níveis para o OBI, para manter a lógica original
        bid_value = sum([float(p) * float(q) for p, q in self.depth['bids'][:5]])
        ask_value = sum([float(p) * float(q) for p, q in self.depth['asks'][:5]])
        if ask_value == 0: return 0
        obi_raw = bid_value / ask_value
        self.obi_history.append(obi_raw)
        return obi_raw

    # --- NOVA LÓGICA DO WFP ---
    def _calculate_wfp(self):
        """Calcula o WFP analisando a profundidade do livro de ofertas por 'muros'."""
        if not self.depth or 'bids' not in self.depth or 'asks' not in self.depth: return 0
        
        bids = self.depth['bids']
        asks = self.depth['asks']
        
        # Calcula o valor total em USDT para cada nível
        bid_values = [float(p) * float(q) for p, q in bids]
        ask_values = [float(p) * float(q) for p, q in asks]
        
        # Encontra o "muro" (a maior ordem) em cada lado
        max_bid_wall = max(bid_values) if bid_values else 0
        max_ask_wall = max(ask_values) if ask_values else 0
        
        # Compara o tamanho relativo dos muros
        total_wall_value = max_bid_wall + max_ask_wall
        if total_wall_value == 0: return 0
        
        # Score vai de -1 (muro de venda dominante) a +1 (muro de compra dominante)
        wfp_raw = (max_bid_wall - max_ask_wall) / total_wall_value
        self.wfp_history.append(wfp_raw)
        return wfp_raw

    def _normalize_value(self, value, history):
        if len(history) < 20: return 0.0
        hist_series = pd.Series(list(history))
        mean, std = hist_series.mean(), hist_series.std()
        if std == 0: return 0.0
        z_score = (value - mean) / std
        return np.tanh(z_score / 1.5)

    def _simulate_sss(self): # Renomeado de _simulate_wfp_and_sss
        sss_raw = np.random.normal(1.1, 0.2)
        self.sss_history.append(sss_raw)
        return sss_raw

class IndicatorEngine:
    def __init__(self, input_queue: Queue, symbols: list):
        self.input_queue = input_queue
        self.symbols = symbols
        self.processors = {symbol: SymbolProcessor(symbol) for symbol in symbols}
        try:
            self.redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)
            self.redis_client.ping()
            logging.info("Conectado ao Redis com sucesso.")
        except redis.exceptions.ConnectionError as e:
            logging.error(f"Não foi possível conectar ao Redis: {e}")
            self.redis_client = None

    def process_data(self):
        logging.info(f"Motor de Análise iniciado para {len(self.symbols)} moedas. Aguardando dados...")
        while True:
            try:
                data = self.input_queue.get()
                symbol = data.get('symbol')
                if not symbol or symbol not in self.processors: continue

                processor = self.processors[symbol]
                current_price = 0.0

                if data['type'] == 'trade':
                    processor.trades.append(data)
                    current_price = data['price']
                elif data['type'] == 'depth':
                    processor.depth = data

                # --- LÓGICA DE CÁLCULO ATUALIZADA ---
                wfp_raw = processor._calculate_wfp() # <-- WFP agora é real
                obi_raw = processor._calculate_obi()
                sss_raw = processor._simulate_sss()  # <-- SSS continua simulado
                
                wfp_norm = processor._normalize_value(wfp_raw, processor.wfp_history)
                obi_norm = processor._normalize_value(np.log(obi_raw) if obi_raw > 0 else 0, pd.Series(list(processor.obi_history)).apply(lambda x: np.log(x) if x > 0 else 0))
                sss_norm = processor._normalize_value(np.log(sss_raw) if sss_raw > 0 else 0, pd.Series(list(processor.sss_history)).apply(lambda x: np.log(x) if x > 0 else 0))

                w_wfp, w_obi, w_sss = 0.5, 0.3, 0.2
                wpsi_final = (w_wfp * wfp_norm) + (w_obi * obi_norm) + (w_sss * sss_norm)

                if self.redis_client and current_price > 0:
                    latest_data = {
                        "symbol": symbol, "price": current_price, "wpsi": wpsi_final,
                        "components": {"wfp": wfp_norm, "obi": obi_norm, "sss": sss_norm},
                        "timestamp": time.time()
                    }
                    self.redis_client.set(f"crypto_data:{symbol}", json.dumps(latest_data))
                    self.redis_client.lpush(f"crypto_history:{symbol}", json.dumps(latest_data))
                    self.redis_client.ltrim(f"crypto_history:{symbol}", 0, 49999)
                    logging.info(f"Redis Updated for {symbol} -> WPSI: {wpsi_final:.4f} | Preço: {current_price:.2f} | WFP (Muro): {wfp_norm:.4f}")

                self.input_queue.task_done()
            except Exception as e:
                logging.error(f"Erro no motor de análise: {e}", exc_info=True)
                time.sleep(5)
