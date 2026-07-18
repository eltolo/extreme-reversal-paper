# Extreme Reversal Paper — Paper Trading en Futuros ROFEX

> **Estrategia:** Mean reversion post caída extrema en PAMP y TXAR.
> **Instrumento:** Futuros ROFEX (costos ~0.73% RT incluido contango).
> **Estado:** ⚠️ PAPER TRADING — sensibilidad a baja latencia.

Basado en EXP-05 del Statistical Edge Lab. Señal validada con features en USD,
entry next_open, costos por evento, split temporal. Ver `auditoria_2.md` para
limitaciones conocidas.

---

## Estrategia

| Componente | Detalle |
|-----------|---------|
| **Evento** | Caída 3d con z-score < -2.0, mercado no BEAR |
| **Activos** | PAMP (futuro PAMP/AGO26), TXAR (futuro TXAR/AGO26) |
| **Hold** | 5 sesiones |
| **Entry** | Open de la sesión siguiente a la señal |
| **Exit** | Close de la 5ta sesión |
| **Dirección** | LONG (reversión alcista post caída) |

## Costos asumidos

| Componente | % |
|-----------|:-:|
| Comisión + fees RT (futuros ROFEX) | 0.46% |
| Contango estimado 5d (~40% anual) | ~0.27% |
| **Costo total estimado por trade** | **~0.73%** |

## Reglas de ejecución

1. Señal se confirma al cierre de la sesión `t`
2. Entry al open de `t+1` (precio estimado como close_usd de `t+1` × CCL)
3. Exit al close de `t+5` (precio estimado como close_usd de `t+5` × CCL)
4. Si `t+5` es fin de semana, exit al siguiente cierre hábil
5. No hay stop loss fijo — la estrategia es mean reversion, no momentum
6. Tamaño fijo: 1 contrato papel por señal

## Dependencias

```python
from shared.lib.trade_registry import TradeRegistry  # registro canónico
```

## Estado actual

| Componente | Estado |
|-----------|--------|
| Signal detector | ✅ `src/signal_detector.py` |
| Position manager | ✅ `src/position_manager.py` |
| Trade registry | ✅ Integración con `shared.lib.trade_registry` |
| Paper loop | ✅ `run_paper.py --loop` |
| Tests | ❌ Pendiente |
| Service systemd | ❌ Pendiente |
