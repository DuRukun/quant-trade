"""Cash account and broker-independent simulation structures. No live executor."""
from dataclasses import dataclass, field
import math


@dataclass(frozen=True)
class TargetIntent:
    decision_id: str
    decision_date: str
    execute_index: int
    exposure: float
    reason: str


@dataclass(frozen=True)
class CashDeploymentIntent:
    decision_id: str
    decision_date: str
    execute_index: int
    reason: str


@dataclass(frozen=True)
class Order:
    decision_id: str
    symbol: str
    quantity: float  # signed shares


@dataclass(frozen=True)
class Fill:
    decision_id: str
    symbol: str
    quantity: float
    price: float
    fee: float
    status: str = "filled"


def price_impact(execution):
    return (execution["slippage_bps"] + execution["spread_bps"] / 2) / 10000


@dataclass
class Portfolio:
    cash: float
    positions: dict = field(default_factory=dict)
    unsettled: list = field(default_factory=list)
    receivables: float = 0.0
    distributions: list = field(default_factory=list)

    def value(self, prices):
        return self.cash + sum(x[1] for x in self.unsettled) + self.receivables + sum(q * prices[s] for s, q in self.positions.items())

    def settle(self, index):
        self.cash += sum(amount for due, amount in self.unsettled if due <= index)
        self.unsettled = [(due, amount) for due, amount in self.unsettled if due > index]

    def corporate_actions(self, day, bars):
        # Called before today's trades: entitlement belongs to prior-session holdings.
        for symbol, bar in bars.items():
            shares = self.positions.get(symbol, 0.0)
            split = bar.get("split", 0)
            if split:
                self.positions[symbol] = shares * split
                shares *= split
            amount = shares * (bar.get("dividend", 0) + bar.get("capital_gain", 0))
            if amount:
                self.receivables += amount
                self.distributions.append({"date": day, "symbol": symbol, "shares": shares,
                                           "entitlement_usd": amount, "status": "unspendable_receivable"})

    def rebalance(self, intent, index, day, prices, weights, execution):
        nav = self.value(prices)
        orders = []
        for symbol in sorted(weights):
            target = nav * intent.exposure * weights[symbol] / prices[symbol]
            if not execution["fractional"]:
                target = math.floor(target + 1e-10)
            orders.append(Order(intent.decision_id, symbol, target - self.positions.get(symbol, 0)))
        return self.execute_orders(intent, index, day, prices, orders, execution)

    def deploy_cash(self, intent, index, day, prices, weights, execution):
        """Spend the settled cash at execution, allocating purchase budgets by ETF weight."""
        orders = []
        buy_multiplier = 1 + price_impact(execution)
        for symbol, weight in sorted(weights.items()):
            budget = max(0, self.cash * weight - execution["commission_usd"])
            quantity = budget / (prices[symbol] * buy_multiplier)
            if not execution["fractional"]:
                quantity = math.floor(quantity + 1e-10)
            orders.append(Order(intent.decision_id, symbol, quantity))
        fills, attempts = self.execute_orders(intent, index, day, prices, orders, execution)
        if not fills and not attempts:
            attempts = [{"date": day, "decision_id": intent.decision_id, "symbol": symbol,
                         "status": "unfilled_cash_deployment_below_minimum"} for symbol in sorted(weights)]
        return fills, attempts

    def execute_orders(self, intent, index, day, prices, orders, execution):
        fills, attempts = [], []
        impact = price_impact(execution)
        # Sales first; their proceeds remain unavailable until settlement.
        for order in sorted(orders, key=lambda o: (o.quantity >= 0, o.symbol)):
            quantity = order.quantity
            if abs(quantity) * prices[order.symbol] < execution["minimum_trade_usd"] or abs(quantity) < 1e-10:
                continue
            fill_price = prices[order.symbol] * (1 + impact if quantity > 0 else 1 - impact)
            fee = execution["commission_usd"]
            if quantity > 0:
                quantity = min(quantity, max(0, (self.cash - fee) / fill_price))
                if not execution["fractional"]:
                    quantity = math.floor(quantity + 1e-10)
                if quantity * prices[order.symbol] < execution["minimum_trade_usd"] or quantity <= 1e-10:
                    attempts.append({"date": day, "decision_id": intent.decision_id, "symbol": order.symbol,
                                     "status": "unfilled_insufficient_settled_cash"})
                    continue
                self.cash -= quantity * fill_price + fee
                if -1e-8 < self.cash < 0:
                    self.cash = 0.0  # floating point cancellation, below one microcent
            else:
                proceeds = -quantity * fill_price - fee
                if proceeds < 0:
                    attempts.append({"date": day, "decision_id": intent.decision_id, "symbol": order.symbol,
                                     "status": "unfilled_fee_exceeds_proceeds"})
                    continue
                self.unsettled.append((index + execution["settlement_sessions"], proceeds))
            self.positions[order.symbol] = self.positions.get(order.symbol, 0) + quantity
            if self.cash < -1e-7 or self.positions[order.symbol] < -1e-7:
                raise ArithmeticError("cash account invariant violated")
            fills.append({"date": day, "decision_id": intent.decision_id, "signal_date": intent.decision_date,
                          "symbol": order.symbol, "quantity": quantity, "reference_price": prices[order.symbol],
                          "fill_price": fill_price, "notional_usd": abs(quantity * fill_price), "commission_usd": fee,
                          "slippage_usd": abs(quantity) * prices[order.symbol] * execution["slippage_bps"] / 10000,
                          "spread_usd": abs(quantity) * prices[order.symbol] * execution["spread_bps"] / 20000,
                          "status": "filled" if abs(quantity - order.quantity) < 1e-8 else "cash_limited_partial_fill"})
        return fills, attempts
