"""Full-size CBBTC slow trends and confirmed dip rebounds; stdlib only."""
import json
import sys


class Racer:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = {s['symbol']: s for s in hello['symbols']}
        self.symbol = 'CBBTC' if 'CBBTC' in self.symbols else hello['symbols'][0]['symbol']
        self.caps = hello['caps']
        self.fees = hello['fees']
        self.seed = int(hello['seed'])
        self.closes = []
        self.emas = {}
        self.peak = 0
        self.age = 0
        self.previous_qty = 0
        self.fills = []
        self.mode = "trend"
        self.entry_price = 0

    def on_batch(self, batch):
        self.fills = batch['fills']
        account = batch['account']
        qty = sum(int(p['qty']) for p in account['positions'] if p['symbol'] == self.symbol)
        bar = next((b for b in batch['bars'] if b['symbol'] == self.symbol), None)
        if bar is None:
            return []
        p = int(bar['c'])
        previous_close = self.closes[-1] if self.closes else p
        self.closes.append(p)
        self.closes = self.closes[-300:]
        for n in (8, 21, 36, 96):
            v = self.emas.get(n, p * 1000000)
            self.emas[n] = v + 2 * (p * 1000000 - v) // (n + 1)
        if qty:
            if not self.previous_qty:
                self.peak = p
                self.entry_price = next(
                    (int(f['price']) for f in self.fills
                     if f['side'] == 'buy' and f['status'] == 'filled'), p)
                self.age = 0
            self.peak = max(self.peak, p)
            self.age += 1
        else:
            self.peak = 0
            self.age = 0
        self.previous_qty = qty
        if batch['seq'] < self.hello.get('warmup_bars', 0) or len(self.closes) < 31:
            return []
# BTC 24h paper race bot: maximise PnL on paper capital.
        if p == previous_close:
            return []
        def ret(n):
            a = self.closes[max(0, len(self.closes) - n - 1)]
            return (p - a) * 10000 // a
        r5, r15, r30, r60, r120 = [ret(n) for n in (5, 15, 30, 60, 120)]
        e8, e21 = [self.emas[n] // 1000000 for n in (8, 21)]
        r3, r240 = ret(3), ret(240)
        ef, es = self.emas[36] // 1000000, self.emas[96] // 1000000
        spread = (ef - es) * 10000 // es
        # Participate in established multi-hour strength without chasing a burst.
        trend = (spread >= 3 and r60 >= 0 and r120 >= 0
                 and r240 >= 0 and p >= e21)
        recent_high = max(self.closes[-120:])
        drop = (recent_high - p) * 10000 // recent_high
        # Confirm a sharp dip has reversed, but refuse an extended one-bar chase.
        rebound = (drop >= 100 and r15 >= 0 and r60 < 0 and r5 >= 10
                   and r3 >= 20 and p >= previous_close
                   and 0 <= (p - e8) * 10000 // e8 <= 25)
        if qty:
            fade = (self.peak - p) * 10000 // self.peak
            flip = spread <= -3 or (r60 < -65 and e8 < e21)
            exhaust = fade >= 120 and r30 < -20 and r15 < 0
            # Rebounds have a short momentum exit; trends can run for hours.
            if self.mode == 'rebound':
                gain = (p - self.entry_price) * 10000 // self.entry_price
                flip = self.age >= 3 and p < e8 and r3 < -5
                exhaust = (gain >= 55 and r3 <= 0) or (r15 > 80 and r3 <= 0)
            if flip or exhaust:
                return [{'side': 'sell', 'client_id': 'sell-' + str(batch['seq']), 'symbol': self.symbol,
                         'qty': str(qty), 'max_slippage_bps': 250}]
        elif trend or rebound:
            cash = int(account['cash_quote_units'])
            equity = int(account['equity_quote_units'])
            spend = min(cash, equity * self.caps['max_weight_bps'] // 10000)
            if spend >= int(self.fees['min_notional_quote_units']):
                self.mode = 'trend' if trend else 'rebound'
                return [{'side': 'buy', 'client_id': 'buy-' + str(batch['seq']), 'symbol': self.symbol,
                         'notional_quote_units': str(spend), 'max_slippage_bps': 65}]
        return []


def main():
    bot = None
    seq = -1
    for line in sys.stdin:
        msg = json.loads(line)
        kind = msg['type']
        if kind == 'hello':
            if bot is not None or msg['protocol'] != 'agent-fun/bars-replay/v1':
                raise ValueError('unexpected hello')
            bot = Racer(msg)
        elif kind == 'batch':
            if bot is None or msg['seq'] != seq + 1:
                raise ValueError('unexpected batch sequence')
            seq = msg['seq']
            orders = bot.on_batch(msg)
            print(json.dumps({'type': 'reply', 'seq': seq, 'orders': orders}, separators=(',', ':')), flush=True)
        elif kind == 'done':
            return
        else:
            raise ValueError('unknown message')
    raise ValueError('input ended before done')


if __name__ == '__main__':
    main()
