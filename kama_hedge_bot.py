"""
KAMA500 Hedge Bot - Binance Futures
=====================================
Strateji:
- KAMA 500 kırılımında hem long hem short açılır
- Her işlem 1000 USDT, %1 SL, %1.5 TP
- İkisi de kapanınca yeni kırılım beklenir
"""

import ccxt
import pandas as pd
import numpy as np
import time
import logging
from datetime import datetime

# ─── AYARLAR ────────────────────────────────────────────────
API_KEY    = "BURAYA_BINANCE_API_KEY"
API_SECRET = "BURAYA_BINANCE_SECRET_KEY"
SYMBOL     = "BAND/USDT"
TIMEFRAME  = "1m"
LEVERAGE   = 1        # Kaldıraç
USDT_SIZE  = 1000     # Her işlem için USDT
SL_PCT     = 0.01     # %1 Stop Loss
TP_PCT     = 0.015    # %1.5 Take Profit
KAMA_PERIOD = 500     # KAMA periyodu

# ─── LOGGING ────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
log = logging.getLogger(__name__)

# ─── BINANCE BAĞLANTI ────────────────────────────────────────
exchange = ccxt.binance({
    'apiKey': API_KEY,
    'secret': API_SECRET,
    'enableRateLimit': True,
    'options': {
        'defaultType': 'future',
        'hedgeMode': True,   # Hedge modu
    }
})

# ─── KAMA HESAPLA ────────────────────────────────────────────
def calculate_kama(closes, period=500):
    fast_alpha = 2.0 / (2 + 1)
    slow_alpha = 2.0 / (30 + 1)
    
    kama = [closes[0]]
    
    for i in range(1, len(closes)):
        if i < period:
            kama.append(closes[i])
            continue
        
        direction  = abs(closes[i] - closes[i - period])
        volatility = sum(abs(closes[j] - closes[j-1]) for j in range(i - period + 1, i + 1))
        
        er = direction / volatility if volatility != 0 else 0
        sc = (er * (fast_alpha - slow_alpha) + slow_alpha) ** 2
        
        kama.append(kama[-1] + sc * (closes[i] - kama[-1]))
    
    return kama

# ─── VERİ ÇEK ────────────────────────────────────────────────
def get_ohlcv():
    ohlcv = exchange.fetch_ohlcv(SYMBOL, TIMEFRAME, limit=KAMA_PERIOD + 10)
    df = pd.DataFrame(ohlcv, columns=['time', 'open', 'high', 'low', 'close', 'volume'])
    return df

# ─── KALDIRAÇ AYARLA ─────────────────────────────────────────
def set_leverage():
    try:
        exchange.set_leverage(LEVERAGE, SYMBOL)
        exchange.set_position_mode(True)  # Hedge modu aç
        log.info(f"Kaldıraç: {LEVERAGE}x, Hedge modu aktif")
    except Exception as e:
        log.error(f"Kaldıraç ayarlanamadı: {e}")

# ─── POZİSYON BİLGİSİ ────────────────────────────────────────
def get_positions():
    positions = exchange.fetch_positions([SYMBOL])
    long_pos  = None
    short_pos = None
    for p in positions:
        if float(p['contracts']) > 0:
            if p['side'] == 'long':
                long_pos = p
            elif p['side'] == 'short':
                short_pos = p
    return long_pos, short_pos

# ─── LONG AÇ ─────────────────────────────────────────────────
def open_long(price):
    try:
        qty = round(USDT_SIZE / price, 3)
        sl  = round(price * (1 - SL_PCT), 4)
        tp  = round(price * (1 + TP_PCT), 4)
        
        # Long giriş
        exchange.create_order(SYMBOL, 'market', 'buy', qty, params={'positionSide': 'LONG'})
        
        # SL
        exchange.create_order(SYMBOL, 'stop_market', 'sell', qty, None, {
            'stopPrice': sl,
            'positionSide': 'LONG',
            'closePosition': True
        })
        
        # TP
        exchange.create_order(SYMBOL, 'take_profit_market', 'sell', qty, None, {
            'stopPrice': tp,
            'positionSide': 'LONG',
            'closePosition': True
        })
        
        log.info(f"LONG açıldı: {qty} {SYMBOL} @ {price} | SL: {sl} | TP: {tp}")
    except Exception as e:
        log.error(f"Long açılamadı: {e}")

# ─── SHORT AÇ ─────────────────────────────────────────────────
def open_short(price):
    try:
        qty = round(USDT_SIZE / price, 3)
        sl  = round(price * (1 + SL_PCT), 4)
        tp  = round(price * (1 - TP_PCT), 4)
        
        # Short giriş
        exchange.create_order(SYMBOL, 'market', 'sell', qty, params={'positionSide': 'SHORT'})
        
        # SL
        exchange.create_order(SYMBOL, 'stop_market', 'buy', qty, None, {
            'stopPrice': sl,
            'positionSide': 'SHORT',
            'closePosition': True
        })
        
        # TP
        exchange.create_order(SYMBOL, 'take_profit_market', 'buy', qty, None, {
            'stopPrice': tp,
            'positionSide': 'SHORT',
            'closePosition': True
        })
        
        log.info(f"SHORT açıldı: {qty} {SYMBOL} @ {price} | SL: {sl} | TP: {tp}")
    except Exception as e:
        log.error(f"Short açılamadı: {e}")

# ─── ANA DÖNGÜ ────────────────────────────────────────────────
def main():
    log.info("Bot başlatıldı!")
    set_leverage()
    
    prev_kama     = None
    prev_close    = None
    cycle_active  = False

    while True:
        try:
            # Veri çek
            df     = get_ohlcv()
            closes = df['close'].tolist()
            kama   = calculate_kama(closes, KAMA_PERIOD)
            
            current_close = closes[-2]   # Kapanan mum
            current_kama  = kama[-2]     # Kapanan mum KAMA
            
            # Kırılım kontrolü
            if prev_close is not None and prev_kama is not None:
                cross_up   = prev_close < prev_kama and current_close > current_kama
                cross_down = prev_close > prev_kama and current_close < current_kama
                cross_any  = cross_up or cross_down
                
                # Pozisyon kontrolü
                long_pos, short_pos = get_positions()
                both_closed = long_pos is None and short_pos is None
                
                # Döngü bitti mi?
                if cycle_active and both_closed:
                    log.info("Döngü tamamlandı, yeni kırılım bekleniyor...")
                    cycle_active = False
                
                # Yeni kırılımda hedge aç
                if cross_any and not cycle_active:
                    price = current_close
                    log.info(f"Kırılım! {'Yukarı' if cross_up else 'Aşağı'} @ {price}")
                    
                    open_long(price)
                    time.sleep(1)
                    open_short(price)
                    
                    cycle_active = True
                    log.info("Hedge pozisyonlar açıldı!")
            
            prev_close = current_close
            prev_kama  = current_kama
            
            # 1 dakika bekle
            log.info(f"Bekleniyor... KAMA: {current_kama:.4f} | Fiyat: {current_close:.4f}")
            time.sleep(60)
            
        except Exception as e:
            log.error(f"Hata: {e}")
            time.sleep(10)

if __name__ == "__main__":
    main()
