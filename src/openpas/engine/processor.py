"""The engine's entry point: replay a contract's history and return values.

``evaluate`` is a pure function. It takes the contract, its transactions, the
pinned product version, market data and a date, and returns the ledger entries
the history produces plus the contract's values on that date. It reads no
files, keeps no state between calls and never touches a network or database,
so the same inputs always give the same outputs.

Order of processing on any one date:

1. Monthiversary: rider charge.
2. Anniversary (every 12th monthiversary): term-end credits for the AV and the
   PIV, then new terms at the newly declared rates, then any pending allocation
   change, then the new contract year's free amount, then the income amount is
   recalculated.
3. A scheduled income payment due that day.
4. Customer transactions effective that day, in the order they were recorded.

[Guess] This ordering is ours; carriers may need to change it, so it is kept in
one place (``ContractRun.replay``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from openpas.contract import (
    ChangeAllocation,
    Contract,
    ElectIncome,
    FullSurrender,
    ReportDeath,
    Reversal,
    Transaction,
    Withdrawal,
)
from openpas.dates import add_months, age_last_birthday, anniversary, monthiversary
from openpas.engine import mva, rider, withdrawals
from openpas.engine.crediting import crediting_method
from openpas.engine.state import (
    DeathClaim,
    IncomeState,
    LedgerEntry,
    Segment,
    State,
    Status,
    SurrenderQuote,
)
from openpas.market import MarketData
from openpas.money import ONE, ZERO
from openpas.product.model import FREQUENCIES_PER_YEAR, ProductVersion


class EngineError(ValueError):
    """The history cannot be processed (for example, a withdrawal larger than allowed)."""


@dataclass(frozen=True)
class ContractValues:
    as_of: date
    status: Status
    contract_year: int
    account_value: Decimal
    segments: dict[str, Decimal]
    protected_income_value: Decimal
    surrender_charge_rate: Decimal
    rider_charge_rate: Decimal | None
    market_value_adjustment: Decimal
    minimum_guaranteed_value: Decimal | None
    surrender_value: Decimal
    free_withdrawal_remaining: Decimal
    locked_payout_rate: Decimal | None
    annual_income: Decimal | None
    income_payment: Decimal | None
    next_income_date: date | None
    death_claim: DeathClaim | None


@dataclass(frozen=True)
class Result:
    values: ContractValues
    ledger: tuple[LedgerEntry, ...] = field(default=())


def evaluate(
    contract: Contract,
    transactions: list[Transaction],
    product: ProductVersion,
    market: MarketData,
    as_of: date,
    known_at: datetime | None = None,
) -> Result:
    """Replay the contract from issue to ``as_of``.

    ``known_at`` limits the history to transactions recorded at or before that
    moment, so a past answer can be reproduced exactly ("as we knew it then").
    """
    if (contract.product_code, contract.product_version) != (product.code, product.version):
        raise EngineError(
            f"Contract {contract.id} is pinned to {contract.product_code} "
            f"v{contract.product_version}, not {product.code} v{product.version}"
        )
    if as_of < contract.issue_date:
        raise EngineError(f"as_of {as_of} is before issue date {contract.issue_date}")
    run = ContractRun(contract, product, market)
    run.validate_issue()
    run.issue()
    pending = _visible(transactions, known_at)
    run.replay(pending, as_of)
    return Result(values=run.values(as_of), ledger=tuple(run.ledger))


def _visible(transactions: list[Transaction], known_at: datetime | None) -> list[Transaction]:
    known = [t for t in transactions if known_at is None or t.recorded_at <= known_at]
    ids = [t.id for t in known]
    if len(ids) != len(set(ids)):
        raise EngineError("Transaction ids must be unique")
    reversed_ids = {t.reverses for t in known if isinstance(t, Reversal)}
    missing = reversed_ids - set(ids)
    if missing:
        raise EngineError(f"Reversal of unknown transaction(s): {sorted(missing)}")
    live = [t for t in known if not isinstance(t, Reversal) and t.id not in reversed_ids]
    return sorted(live, key=lambda t: (t.effective_date, t.recorded_at, t.id))


class ContractRun:
    """One contract being processed. ``evaluate`` drives it from issue to a date.

    The public step methods (``issue``, ``charge_rider``, ``anniversary``,
    ``pay_income``, ``apply``, ``quote``, ``values``) are the engine's building
    blocks. ``openpas.testing.StepHarness`` calls them one at a time on a
    prepared state, so a rule can be tested without issuing a policy and
    replaying its whole history.
    """

    def __init__(self, contract: Contract, product: ProductVersion, market: MarketData) -> None:
        self.c = contract
        self.p = product
        self.m = market
        self.r = product.rounding
        self.ledger: list[LedgerEntry] = []
        self.s = State()
        if product.rider.module != rider.MODULE:
            raise EngineError(f"Unsupported rider module {product.rider.module!r}")
        if product.mva is not None and product.mva.module != mva.MODULE:
            raise EngineError(f"Unsupported MVA module {product.mva.module!r}")

    # ----------------------------------------------------------------- issue
    def validate_issue(self) -> None:
        c, p = self.c, self.p
        if not 1 <= len(c.covered_lives) <= 2:
            raise EngineError("A contract covers one or two lives")
        for life in c.covered_lives:
            age = age_last_birthday(life.birth_date, c.issue_date)
            if not p.min_issue_age <= age <= p.max_issue_age:
                raise EngineError(
                    f"Life {life.id} is {age} at issue; allowed ages are "
                    f"{p.min_issue_age} to {p.max_issue_age}"
                )
        if not p.min_premium <= c.premium <= p.max_premium:
            raise EngineError(f"Premium {c.premium} is outside {p.min_premium}-{p.max_premium}")
        self._check_allocation(c.allocation)

    def _check_allocation(self, allocation: dict[str, Decimal]) -> None:
        unknown = set(allocation) - set(self.p.strategies)
        if unknown:
            raise EngineError(f"Unknown strategies in allocation: {sorted(unknown)}")
        if any(v < ZERO for v in allocation.values()) or sum(allocation.values(), ZERO) != ONE:
            raise EngineError("Allocation shares must be non-negative and add up to 1")

    def issue(self) -> None:
        c, s = self.c, self.s
        s.status = Status.ACTIVE
        s.allocation = dict(c.allocation)
        s.living = [life.id for life in c.covered_lives]
        s.piv = rider.initial_piv(c.premium, self.p.rider, self.r)
        amounts = self._split_by_allocation(c.premium, s.allocation)
        s.segments = {
            sid: Segment(sid, amounts[sid], c.issue_date, self.p.declared(sid, c.issue_date))
            for sid in s.allocation
        }
        s.rider_charge_rate = self.p.rider.charge_rate_for_year_starting(c.issue_date)
        if self.p.mva is not None:
            s.mva_issue_rate = self.m.index_value(self.p.mva.reference_rate, c.issue_date)
        if self.p.minimum_value is not None:
            s.minimum_value = self.r.money(c.premium * self.p.minimum_value.percent_of_premium)
        self._start_contract_year(1)
        self._post(c.issue_date, "ISSUE", c.premium, note=f"PIV bonus {self.p.rider.piv_bonus}")

    def _split_by_allocation(
        self, amount: Decimal, allocation: dict[str, Decimal]
    ) -> dict[str, Decimal]:
        parts = {k: self.r.money(amount * v) for k, v in allocation.items()}
        largest = max(allocation, key=lambda k: (allocation[k], k))
        parts[largest] += amount - sum(parts.values(), ZERO)
        return parts

    # ---------------------------------------------------------------- replay
    def replay(self, pending: list[Transaction], as_of: date) -> None:
        s = self.s
        month = 1
        queue = list(pending)
        while True:
            candidates = [monthiversary(self.c.issue_date, month)]
            if s.income is not None and s.status in (Status.INCOME, Status.GUARANTEED_INCOME):
                candidates.append(s.income.next_payment)
            if queue:
                candidates.append(queue[0].effective_date)
            day = min(candidates)
            if day > as_of:
                return
            todays = []
            while queue and queue[0].effective_date == day:
                todays.append(queue.pop(0))
            if day == candidates[0]:
                self.monthiversary(day, month)
                month += 1
            if (
                s.income is not None
                and s.status in (Status.INCOME, Status.GUARANTEED_INCOME)
                and s.income.next_payment == day
            ):
                self.pay_income(day)
            for t in todays:
                if s.status.is_closed:
                    raise EngineError(
                        f"Transaction {t.id} on {day} comes after the contract closed ({s.status})"
                    )
                self.apply(t)
            if s.status.is_closed and not queue:
                return

    # ------------------------------------------------------- scheduled events
    def monthiversary(self, day: date, month: int) -> None:
        """Month ``month`` since issue: rider charge, then anniversary work every 12th."""
        if self.s.status.is_closed:
            return
        self.charge_rider(day)
        if month % 12 == 0:
            self.anniversary(day, month // 12)

    def charge_rider(self, day: date) -> None:
        """Take one monthly rider charge from the AV."""
        charge = rider.monthly_charge(
            self.s.account_value, self.p.rider, self.r, self.s.rider_charge_rate
        )
        if charge > ZERO:
            self._deduct(charge)
            self._post(day, "RIDER_CHARGE", charge)

    def anniversary(self, day: date, year: int) -> None:
        """End of contract year ``year``: credits, renewals, new year, income recalculation."""
        s, p = self.s, self.p
        av_before = s.account_value
        weighted = ZERO
        for seg in s.segments.values():
            strategy = p.strategies[seg.strategy_id]
            method = crediting_method(strategy.method)
            rate = method(strategy, seg.declared, self.m, seg.term_start, day)
            seg.last_rate = rate
            if av_before > ZERO:
                weighted += seg.value * rate
                credit = self.r.money(seg.value * rate)
                seg.value += credit
                self._post(
                    day, "INTEREST_CREDIT", credit, note=f"{seg.strategy_id} rate {rate:.6f}"
                )
        if av_before > ZERO:
            blended = weighted / av_before
            credit = rider.piv_credit(s.piv, blended, p.rider, self.r)
            s.piv += credit
            self._post(day, "PIV_CREDIT", credit, note=f"AV rate {blended:.6f}")
        elif s.status is Status.GUARANTEED_INCOME and s.income is not None:
            # No AV left: grow the payment using the notional allocation.
            blended = sum(
                (s.allocation.get(k, ZERO) * seg.last_rate for k, seg in s.segments.items()),
                ZERO,
            )
            old = s.income.annual_amount
            s.income.annual_amount = rider.grow_guaranteed_income(old, blended, p.rider, self.r)
            self._post(
                day,
                "GUARANTEED_INCOME_GROWTH",
                s.income.annual_amount - old,
                note=f"rate {blended:.6f}",
            )
        self._renew_terms(day)
        if s.minimum_value is not None and self.p.minimum_value is not None:
            s.minimum_value = self.r.money(
                s.minimum_value * (ONE + self.p.minimum_value.accumulation_rate)
            )
        self._start_contract_year(year + 1)
        new_charge = p.rider.charge_rate_for_year_starting(day)
        if new_charge != s.rider_charge_rate:
            s.rider_charge_rate = new_charge
            self._post(day, "RIDER_CHARGE_RATE_CHANGED", ZERO, note=f"annual rate {new_charge}")
        if s.status is Status.INCOME and s.income is not None:
            recalculated = rider.annual_income(s.piv, s.income.locked_rate, self.r)
            if self.p.rider.income_never_decreases:
                recalculated = max(recalculated, s.income.annual_amount)
            s.income.annual_amount = recalculated
            self._post(day, "INCOME_RECALCULATED", s.income.annual_amount)

    def _renew_terms(self, day: date) -> None:
        s = self.s
        if s.pending_allocation is not None:
            s.allocation = s.pending_allocation
            s.pending_allocation = None
            amounts = self._split_by_allocation(s.account_value, s.allocation)
            self._post(day, "ALLOCATION_APPLIED", s.account_value)
        else:
            amounts = {k: seg.value for k, seg in s.segments.items()}
        s.segments = {
            sid: Segment(sid, amounts.get(sid, ZERO), day, self.p.declared(sid, day))
            for sid in s.allocation
            if s.allocation[sid] > ZERO or amounts.get(sid, ZERO) > ZERO
        }

    def _start_contract_year(self, year: int) -> None:
        s = self.s
        s.contract_year = year
        s.free_remaining = (
            withdrawals.free_amount_for_year(s.account_value, self.p.free_withdrawal_rate, self.r)
            if s.status is Status.ACTIVE
            else self.r.money(ZERO)
        )

    def pay_income(self, day: date) -> None:
        """Pay the scheduled income payment due on ``day``."""
        s = self.s
        if s.income is None:
            raise EngineError(f"No income has been elected, so nothing is due on {day}")
        n = FREQUENCIES_PER_YEAR[s.income.frequency]
        payment = self.r.money(s.income.annual_amount / n)
        av = s.account_value
        from_av = min(payment, av)
        if from_av > ZERO:
            cut = (
                rider.proportional_reduction(s.piv, from_av, av, self.r)
                if self.p.rider.income_payments_reduce_piv
                else ZERO
            )
            self._deduct(from_av)
            s.piv -= cut
            self._reduce_minimum_value(from_av)
        from_insurer = payment - from_av
        self._post(
            day,
            "INCOME_PAYMENT",
            payment,
            note=f"from AV {from_av}, from guarantee {from_insurer}",
        )
        if s.status is Status.INCOME and s.account_value == ZERO:
            s.status = Status.GUARANTEED_INCOME
            s.piv = self.r.money(ZERO)
            self._post(day, "AV_EXHAUSTED", ZERO, note="income continues under the guarantee")
        s.income.payments_made += 1
        s.income.next_payment = _payment_date(
            s.income.election_date, s.income.frequency, s.income.payments_made
        )

    # ------------------------------------------------------------ transactions
    def apply(self, t: Transaction) -> None:
        """Apply one customer transaction."""
        if isinstance(t, Withdrawal):
            self._withdrawal(t)
        elif isinstance(t, FullSurrender):
            self._full_surrender(t.effective_date, t.id)
        elif isinstance(t, ElectIncome):
            self._elect_income(t)
        elif isinstance(t, ChangeAllocation):
            self._check_allocation(t.allocation)
            if self.s.status.is_closed:
                raise EngineError("Allocation cannot change on a closed contract")
            self.s.pending_allocation = dict(t.allocation)
            self._post(t.effective_date, "ALLOCATION_CHANGE_REQUESTED", ZERO, t.id)
        elif isinstance(t, ReportDeath):
            self._death(t)
        else:  # pragma: no cover - guarded by the type system
            raise EngineError(f"Unsupported transaction {type(t).__name__}")

    def _withdrawal(self, t: Withdrawal) -> None:
        s, day = self.s, t.effective_date
        if t.amount <= ZERO:
            raise EngineError(f"{t.id}: withdrawal amount must be positive")
        if s.status is Status.GUARANTEED_INCOME:
            raise EngineError(f"{t.id}: no account value left to withdraw")
        av = s.account_value
        if t.amount >= av:
            # Taking everything (or more) is a full surrender; during income it
            # also ends the income guarantee.
            self._full_surrender(day, t.id)
            return
        q = self.quote(day, t.amount)
        if s.status is Status.ACTIVE:
            s.free_remaining -= t.amount - q.charged
        cut = rider.proportional_reduction(s.piv, t.amount, av, self.r)
        self._deduct(t.amount)
        s.piv -= cut
        self._reduce_minimum_value(t.amount)
        self._post(day, "WITHDRAWAL", t.amount, t.id, note=f"net paid {q.net}")
        self._post_quote(day, q, t.id)
        self._post(day, "PIV_REDUCTION", cut, t.id)
        if s.status is Status.INCOME and s.income is not None:
            s.income.annual_amount = rider.annual_income(s.piv, s.income.locked_rate, self.r)
            self._post(day, "INCOME_RECALCULATED", s.income.annual_amount, t.id)

    def _full_surrender(self, day: date, txn_id: str) -> None:
        s = self.s
        if s.status is Status.GUARANTEED_INCOME:
            raise EngineError(f"{txn_id}: no cash value to surrender")
        av = s.account_value
        q = self.quote(day, None)
        self._deduct(av)
        s.piv = self.r.money(ZERO)
        s.free_remaining = self.r.money(ZERO)
        s.minimum_value = None if s.minimum_value is None else self.r.money(ZERO)
        s.status = Status.SURRENDERED
        self._post(day, "FULL_SURRENDER", av, txn_id, note=f"net paid {q.net}")
        self._post_quote(day, q, txn_id)

    # ------------------------------------------------------- surrender values
    def quote(self, day: date, amount: Decimal | None) -> SurrenderQuote:
        """Price taking ``amount`` (None: everything) out of the AV on ``day``.

        Surrender charge and MVA apply to the part above the free amount (all of
        it during income). A full surrender never pays less than the minimum
        guaranteed surrender value.
        """
        s, p = self.s, self.p
        av = s.account_value
        full = amount is None
        gross = av if amount is None else amount
        free = s.free_remaining if s.status is Status.ACTIVE else ZERO
        charged = max(ZERO, gross - free)
        rate = p.surrender_charge_rate(s.contract_year)
        charge = withdrawals.surrender_charge(charged, rate, self.r)
        factor = ZERO
        if (
            p.mva is not None
            and s.mva_issue_rate is not None
            and charged > ZERO
            and (s.status is Status.ACTIVE or p.mva.applies_to_income_excess)
        ):
            months = mva.months_remaining(self.c.issue_date, p.surrender_period_years, day)
            if months > 0:
                current = self.m.index_value(p.mva.reference_rate, day)
                factor = mva.factor(s.mva_issue_rate, current, p.mva.spread, months)
        adjustment = self.r.money(charged * factor)
        net = gross - charge + adjustment
        top_up = ZERO
        if full and s.minimum_value is not None and net < s.minimum_value:
            top_up = s.minimum_value - net
            net = s.minimum_value
        if net < ZERO:
            # [Guess] On a partial withdrawal the charge and a negative MVA can
            # take at most the whole withdrawal.
            adjustment -= net
            net = ZERO
        return SurrenderQuote(
            gross=gross,
            charged=charged,
            surrender_charge=charge,
            mva_factor=factor,
            market_value_adjustment=adjustment,
            minimum_value_top_up=self.r.money(top_up),
            net=self.r.money(net),
        )

    def _post_quote(self, day: date, q: SurrenderQuote, txn_id: str) -> None:
        if q.surrender_charge > ZERO:
            rate = self.p.surrender_charge_rate(self.s.contract_year)
            self._post(day, "SURRENDER_CHARGE", q.surrender_charge, txn_id, note=f"rate {rate}")
        if q.market_value_adjustment != ZERO:
            self._post(
                day,
                "MARKET_VALUE_ADJUSTMENT",
                q.market_value_adjustment,
                txn_id,
                note=f"factor {q.mva_factor:.6f}",
            )
        if q.minimum_value_top_up > ZERO:
            self._post(day, "MINIMUM_VALUE_TOP_UP", q.minimum_value_top_up, txn_id)

    def _reduce_minimum_value(self, amount: Decimal) -> None:
        """[Guess] Every dollar out of the AV lowers the minimum value dollar for dollar."""
        if self.s.minimum_value is not None:
            self.s.minimum_value = max(self.r.money(ZERO), self.s.minimum_value - amount)

    def _elect_income(self, t: ElectIncome) -> None:
        s, p, day = self.s, self.p, t.effective_date
        if s.status is not Status.ACTIVE:
            raise EngineError(f"{t.id}: income can only be elected on an active contract")
        if t.frequency not in p.rider.income_frequencies:
            raise EngineError(f"{t.id}: frequency {t.frequency!r} is not offered")
        lives = [life for life in self.c.covered_lives if life.id in s.living]
        youngest = max(lives, key=lambda life: life.birth_date)
        age = age_last_birthday(youngest.birth_date, day)
        if not p.rider.min_election_age <= age < p.rider.max_election_age:
            raise EngineError(
                f"{t.id}: income may start from the {p.rider.min_election_age}th birthday "
                f"and before the {p.rider.max_election_age}th; the youngest covered "
                f"life is {age}"
            )
        joint = len(lives) == 2
        locked = p.rider.payout_rate(age, joint)
        s.status = Status.INCOME
        s.free_remaining = self.r.money(ZERO)
        s.income = IncomeState(
            election_date=day,
            frequency=t.frequency,
            joint=joint,
            locked_rate=locked,
            annual_amount=rider.annual_income(s.piv, locked, self.r),
            next_payment=day,  # [Guess] first payment on the election date
        )
        self._post(
            day,
            "INCOME_ELECTED",
            s.income.annual_amount,
            t.id,
            note=f"age {age}, {'joint' if joint else 'single'}, rate {locked}",
        )
        # The first payment is due today; pay it now so it follows the election.
        self.pay_income(day)

    def _death(self, t: ReportDeath) -> None:
        s, day = self.s, t.effective_date
        if t.life_id not in s.living:
            raise EngineError(f"{t.id}: {t.life_id!r} is not a living covered life")
        s.living.remove(t.life_id)
        self._post(day, "DEATH_REPORTED", ZERO, t.id, note=t.life_id)
        in_income = s.status in (Status.INCOME, Status.GUARANTEED_INCOME)
        if in_income and s.living:
            return  # joint income continues while one covered life lives
        if s.status is Status.ACTIVE and s.living and t.life_id != self.c.covered_lives[0].id:
            # [Guess] Before income, the second covered life dying leaves the
            # annuitant's contract in force with income on the survivor's life.
            return
        if s.status is Status.GUARANTEED_INCOME:
            s.status = Status.TERMINATED
            self._post(day, "INCOME_ENDED", ZERO, t.id)
            return
        wait_end = anniversary(self.c.issue_date, self.p.rider.death_piv_wait_years)
        piv_available = day >= wait_end
        av = s.account_value
        s.death_claim = DeathClaim(
            date_of_death=day,
            account_value=av,
            protected_income_value=s.piv,
            piv_available=piv_available,
            annuitization_basis=s.piv if piv_available else av,
            lump_sum=av,
        )
        s.status = Status.DEATH_CLAIM
        self._post(
            day,
            "DEATH_CLAIM_OPENED",
            s.death_claim.annuitization_basis,
            t.id,
            note="PIV basis" if piv_available else "AV basis (within wait period)",
        )

    # ---------------------------------------------------------------- helpers
    def _deduct(self, amount: Decimal) -> None:
        balances = {k: seg.value for k, seg in self.s.segments.items()}
        for k, part in withdrawals.split_pro_rata(amount, balances, self.r).items():
            self.s.segments[k].value -= part

    def _post(
        self, day: date, kind: str, amount: Decimal, txn_id: str | None = None, note: str = ""
    ) -> None:
        self.ledger.append(
            LedgerEntry(
                date=day,
                kind=kind,
                amount=self.r.money(amount),
                account_value=self.s.account_value,
                protected_income_value=self.s.piv,
                transaction_id=txn_id,
                note=note,
            )
        )

    def values(self, as_of: date) -> ContractValues:
        s = self.s
        av = s.account_value
        rate = self.p.surrender_charge_rate(s.contract_year)
        open_with_cash = s.status in (Status.ACTIVE, Status.INCOME)
        q = self.quote(as_of, None) if open_with_cash else None
        income = s.income if s.status in (Status.INCOME, Status.GUARANTEED_INCOME) else None
        payment = None
        if income is not None:
            payment = self.r.money(income.annual_amount / FREQUENCIES_PER_YEAR[income.frequency])
        return ContractValues(
            as_of=as_of,
            status=s.status,
            contract_year=s.contract_year,
            account_value=av,
            segments={k: seg.value for k, seg in s.segments.items()},
            protected_income_value=s.piv,
            surrender_charge_rate=rate if open_with_cash else ZERO,
            rider_charge_rate=s.rider_charge_rate if open_with_cash else None,
            market_value_adjustment=q.market_value_adjustment if q else self.r.money(ZERO),
            minimum_guaranteed_value=s.minimum_value,
            surrender_value=q.net if q else self.r.money(ZERO),
            free_withdrawal_remaining=s.free_remaining
            if s.status is Status.ACTIVE
            else self.r.money(ZERO),
            locked_payout_rate=income.locked_rate if income else None,
            annual_income=income.annual_amount if income else None,
            income_payment=payment,
            next_income_date=income.next_payment if income else None,
            death_claim=s.death_claim,
        )


def _payment_date(election: date, frequency: str, n: int) -> date:
    """Date of payment number n (0 = the election date)."""
    if frequency == "biweekly":
        return election + timedelta(days=14 * n)
    months = 12 // FREQUENCIES_PER_YEAR[frequency]
    return add_months(election, months * n)
