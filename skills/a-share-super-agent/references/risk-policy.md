# Risk Policy

## Required disclosure

- State that output is research and decision support, not an order, guarantee, or promise of returns.
- State an absolute data cut-off in `Asia/Shanghai` and the market state.
- State status, confidence, the exact downgrade reason, and known gaps.
- Keep broker connectivity, order submission, and money movement disabled.

## Critical evidence gates

Apply these gates through `ashare-agent research INPUT --output PATH --json`.
The `orchestration-v1` audit envelope makes the risk decision explicit. An
irreversible risk veto returns `insufficient_data` with exit code 3; the core
adviser, agent consensus, LLMs, and MiroFish cannot clear it. MiroFish is only
downstream of the frozen base analysis.

Return `insufficient_data` when any condition holds:

- Security identity or exchange is ambiguous or outside A-shares.
- A critical price/date pair lacks two independent confirmations.
- A material filing, corporate action, suspension, or adjustment issue is unresolved.
- Valuation depends on missing financial inputs or unexplained units/periods.
- A backtest omits fees, slippage, corporate actions, or bias controls.
- A critical source uses plaintext HTTP, disabled TLS, or unknown provenance.
- Any validation round fails critically.
- The first-party provenance-tagged news and policy adapter is missing.
- Historical independence is missing for price evidence.
- Exact official filing extraction is missing for a reported financial value.
- Capital-flow evidence is only `provider_derived` and cannot be independently reproduced.

This release is not a complete fundamentals or news data product.

Keep only verified facts and recovery steps in an `insufficient_data` response.

## Evidence-weighted scenario display

Evidence-weighted scenario weights may summarize the verified portion of a
single-stock analysis even when an irreversible risk veto blocks a directional
conclusion. They are not calibrated forecast probabilities and cannot change
status, confidence, or execution controls.

- Use the fixed 20 completed A-share trading sessions and 6 to 12 months
  horizons from the report contract.
- Missing factors reduce coverage and contract the result toward `50% / 50%`;
  never score missing evidence as neutral.
- Suppress both numbers when identity or the latest completed session fails, or
  when no factor evidence is available.
- Keep the veto visible beside the weights and forbid buy/sell, position,
  target-price, timing, or guaranteed-return language.
- Never connect a broker, submit an order, or use a percentage to imply that a
  critical evidence gap has passed.

## Position and timing language

- Ask for or explicitly assume horizon and loss tolerance.
- Express entries as conditional zones/triggers, never certainty.
- Offer size ranges only from explicit constraints; never impose a universal percentage.
- Include an adverse scenario and an invalidation trigger.
- Account for T+1, board-specific price limits, ST treatment, suspension, lot size, liquidity, fees, stamp duty, and slippage.
- Never submit, simulate submitting, or claim completion of an order.

## Valuation and backtests

- Use industry-appropriate bear/base/bull cases and sensitivity ranges.
- Distinguish market price, calculated value, scenario range, and margin of safety.
- Use point-in-time constituents/fundamentals and adjusted corporate-action data.
- Separate selection, validation, and out-of-sample evaluation.
- Report drawdown, turnover, exposure, hit rate, costs, and benchmark comparison.

## Confidence

- **High:** all three rounds pass; critical facts agree; evidence is timely; sensitivity is bounded.
- **Medium:** all rounds complete with non-critical warnings or model uncertainty.
- **Low:** material non-critical gaps/conflicts remain; avoid directional language.
- **Insufficient:** a critical gate fails; use `insufficient_data`.

Never raise confidence because multiple agents or a simulation agree. Scenario output cannot alter base confidence.
