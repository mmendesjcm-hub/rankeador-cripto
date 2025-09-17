# Arquivo: collectors/binance_ws_collector.py (Revertido para a VERSÃO 3)

import asyncio
import websockets
import json
import time
import logging
import os
from queue import Queue
from threading import Thread
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from analysis.indicator_engine import IndicatorEngine

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

async def binance_handler(symbols: list, output_queue: Queue):
    streams = []
    for symbol in symbols:
        streams.append(f"{symbol.lower()}@trade")
        # --- MUDANÇA IMPORTANTE: Precisamos de mais profundidade para ver os muros ---
        streams.append(f"{symbol.lower()}@depth20@1000ms") # <-- Alterado de depth5 para depth20
    
    stream_path = "/".join(streams)
    url = f"wss://stream.binance.com:9443/stream?streams={stream_path}"
    
    logging.info(f"Conectando ao WebSocket da Binance para {len(symbols)} moedas.")
    
    while True:
        try:
            async with websockets.connect(url) as ws:
                logging.info("Conectado com sucesso ao WebSocket da Binance.")
                while True:
                    message = await ws.recv()
                    data = json.loads(message)
                    
                    stream_data = data.get('data', {})
                    stream_name = data.get('stream', '')
                    
                    symbol_from_stream = stream_name.split('@')[0].upper()

                    if '@trade' in stream_name:
                        trade_data = {'type': 'trade', 'symbol': symbol_from_stream, 'price': float(stream_data['p']), 'quantity': float(stream_data['q']), 'timestamp': stream_data['T']}
                        output_queue.put(trade_data)
                    
                    elif '@depth' in stream_name:
                        depth_data = {'type': 'depth', 'symbol': symbol_from_stream, 'bids': stream_data['bids'], 'asks': stream_data['asks'], 'timestamp': int(time.time() * 1000)}
                        output_queue.put(depth_data)

        except Exception as e:
            logging.error(f"Erro no WebSocket: {e}. Tentando reconectar em 10 segundos...")
            await asyncio.sleep(10)

def start_asyncio_loop(symbols, data_queue):
    asyncio.run(binance_handler(symbols, data_queue))

if __name__ == '__main__':
    SYMBOLS_TO_MONITOR = os.getenv('CRYPTO_SYMBOLS', 'BTCUSDT,ETHUSDT,SOLUSDT,BNBUSDT,AVAXUSDT').split(',')
    data_queue = Queue()
    engine = IndicatorEngine(input_queue=data_queue, symbols=SYMBOLS_TO_MONITOR)
    engine_thread = Thread(target=engine.process_data, daemon=True)
    engine_thread.start()
    collector_thread = Thread(target=start_asyncio_loop, args=(SYMBOLS_TO_MONITOR, data_queue), daemon=True)
    collector_thread.start()
    while True:
        logging.info(f"Processo principal do Worker está ativo, monitorando {len(SYMBOLS_TO_MONITOR)} moedas...")
        time.sleep(60)
