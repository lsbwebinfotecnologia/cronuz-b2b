'use client';

import React, { useMemo, useState } from 'react';
import { BarChart3, TrendingUp } from 'lucide-react';
import { DailySeriesPoint, fmtBRL, fmtCompactBRL, fmtInt, fmtPct } from './types';

interface DailySalesChartProps {
  series: DailySeriesPoint[];
  todayIso: string;
}

const WEEKDAY_LABELS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom'];

export function DailySalesChart({ series, todayIso }: DailySalesChartProps) {
  const [mode, setMode] = useState<'daily' | 'cumulative'>('daily');
  const [selectedIdx, setSelectedIdx] = useState<number | null>(null);

  const hasGoal = useMemo(
    () => series.some((s) => s.daily_goal > 0 || s.cumulative_goal > 0),
    [series]
  );

  const activePoint = useMemo(() => {
    if (!series.length) return null;
    if (selectedIdx !== null && series[selectedIdx]) return series[selectedIdx];
    return series[series.length - 1];
  }, [series, selectedIdx]);

  const maxDaily = useMemo(() => {
    const vals = series.flatMap((s) => [s.venda_liquida_real, s.daily_goal || 0]);
    return Math.max(1, ...vals);
  }, [series]);

  const maxCumulative = useMemo(() => {
    const vals = series.flatMap((s) => [s.cumulative_real, s.cumulative_goal || 0]);
    return Math.max(1, ...vals);
  }, [series]);

  if (!series.length) {
    return (
      <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5 text-center">
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Nenhuma movimentação diária no período selecionado.
        </p>
      </div>
    );
  }

  // Cálculo de pontos SVG para modo acumulado
  const svgW = 720;
  const svgH = 210;
  const padL = 10;
  const padR = 10;
  const padT = 16;
  const padB = 18;
  const plotW = svgW - padL - padR;
  const plotH = svgH - padT - padB;

  const getX = (i: number) =>
    series.length <= 1 ? padL + plotW / 2 : padL + (i / (series.length - 1)) * plotW;
  const getY = (val: number) => padT + plotH - (Math.max(0, val) / maxCumulative) * plotH;

  const realLinePoints = series.map((p, i) => `${getX(i).toFixed(1)},${getY(p.cumulative_real).toFixed(1)}`).join(' ');
  const realAreaPoints = `${getX(0).toFixed(1)},${(padT + plotH).toFixed(1)} ${realLinePoints} ${getX(series.length - 1).toFixed(1)},${(padT + plotH).toFixed(1)}`;
  const goalLinePoints = hasGoal
    ? series.map((p, i) => `${getX(i).toFixed(1)},${getY(p.cumulative_goal).toFixed(1)}`).join(' ')
    : '';

  const goalLinePct = hasGoal && series[0].daily_goal > 0
    ? Math.min(98, (series[0].daily_goal / maxDaily) * 100)
    : null;

  return (
    <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 md:p-5 shadow-sm">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-4">
        <div>
          <h3 className="text-sm md:text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
            {mode === 'daily' ? (
              <BarChart3 className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            ) : (
              <TrendingUp className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
            )}
            Evolução de Vendas {mode === 'daily' ? 'Dia a Dia' : 'Acumulada × Meta'}
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Toque ou passe o mouse em um dia para ver detalhes de cupons, exemplares e meta.
          </p>
        </div>

        <div className="inline-flex rounded-xl bg-slate-100 dark:bg-slate-800 p-1 self-start sm:self-auto">
          <button
            type="button"
            onClick={() => setMode('daily')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              mode === 'daily'
                ? 'bg-white dark:bg-slate-700 text-indigo-600 dark:text-indigo-300 shadow-sm'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
            }`}
          >
            Dia a Dia
          </button>
          <button
            type="button"
            onClick={() => setMode('cumulative')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
              mode === 'cumulative'
                ? 'bg-white dark:bg-slate-700 text-indigo-600 dark:text-indigo-300 shadow-sm'
                : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
            }`}
          >
            Acumulado × Meta
          </button>
        </div>
      </div>

      {/* Resumo interativo do dia selecionado */}
      {activePoint && (
        <div className="mb-4 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/80 dark:border-slate-700/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="px-2 py-0.5 rounded-md bg-indigo-100 dark:bg-indigo-500/20 text-indigo-700 dark:text-indigo-300 text-xs font-bold">
              {WEEKDAY_LABELS[activePoint.weekday] || ''} {activePoint.label}
              {activePoint.date === todayIso ? ' (Hoje)' : ''}
            </span>
            <span className="text-[13px] font-bold text-slate-900 dark:text-white">
              {mode === 'daily'
                ? fmtBRL(activePoint.venda_liquida_real)
                : fmtBRL(activePoint.cumulative_real)}
            </span>
            {hasGoal && (
              <span className="text-xs text-slate-500 dark:text-slate-400">
                vs Meta {mode === 'daily' ? 'diária' : 'acumulada'}:{' '}
                <strong className="text-slate-700 dark:text-slate-200">
                  {mode === 'daily'
                    ? fmtBRL(activePoint.daily_goal)
                    : fmtBRL(activePoint.cumulative_goal)}
                </strong>
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-600 dark:text-slate-300">
            <span>
              <strong>{fmtInt(activePoint.qtd_cupons)}</strong> cupons
            </span>
            <span>
              <strong>{fmtInt(activePoint.qtd_vendida)}</strong> ex.
            </span>
            {activePoint.margem_pct !== null && (
              <span>
                Margem <strong>{fmtPct(activePoint.margem_pct, 1)}</strong>
              </span>
            )}
          </div>
        </div>
      )}

      {mode === 'daily' ? (
        <div className="relative">
          <div className="overflow-x-auto pb-2">
            <div
              className="relative h-52 flex items-end gap-1.5 pt-4"
              style={{ minWidth: series.length > 14 ? `${series.length * 26}px` : '100%' }}
            >
              {/* Linha horizontal tracejada da Meta Diária */}
              {goalLinePct !== null && (
                <div
                  className="absolute left-0 right-0 border-t-2 border-dashed border-amber-500/80 pointer-events-none z-10 flex justify-end"
                  style={{ bottom: `${Math.max(12, goalLinePct * 0.85 + 14)}%` }}
                >
                  <span className="text-xs font-semibold text-amber-700 dark:text-amber-300 bg-amber-50/95 dark:bg-amber-950/90 px-1.5 py-0.5 rounded -mt-3 mr-1 border border-amber-300/60">
                    Meta/dia {fmtCompactBRL(series[0].daily_goal)}
                  </span>
                </div>
              )}

              {series.map((pt, idx) => {
                const heightPct = Math.max(2, (Math.max(0, pt.venda_liquida_real) / maxDaily) * 100);
                const isToday = pt.date === todayIso;
                const isWeekend = pt.weekday === 5 || pt.weekday === 6;
                const isAboveGoal = hasGoal && pt.daily_goal > 0 && pt.venda_liquida_real >= pt.daily_goal;
                const isSelected = activePoint?.date === pt.date;

                let barColor = 'bg-indigo-500/85 hover:bg-indigo-600';
                if (isToday) {
                  barColor = 'bg-emerald-500 hover:bg-emerald-600';
                } else if (isAboveGoal) {
                  barColor = 'bg-indigo-600 hover:bg-indigo-700';
                } else if (isWeekend) {
                  barColor = 'bg-violet-400/85 hover:bg-violet-500';
                }

                return (
                  <button
                    key={pt.date}
                    type="button"
                    onClick={() => setSelectedIdx(idx)}
                    onMouseEnter={() => setSelectedIdx(idx)}
                    className="flex-1 flex flex-col items-center justify-end h-full group cursor-pointer focus:outline-none min-w-[20px]"
                    title={`${pt.label}: ${fmtBRL(pt.venda_liquida_real)} (${pt.qtd_cupons} cupons)`}
                  >
                    <div className="w-full flex-1 flex items-end justify-center px-0.5">
                      <div
                        className={`w-full max-w-[30px] rounded-t-md transition-all ${barColor} ${
                          isSelected ? 'ring-2 ring-offset-1 ring-indigo-500 dark:ring-offset-slate-900' : ''
                        }`}
                        style={{ height: `${heightPct}%` }}
                      />
                    </div>
                    <span
                      className={`mt-1.5 text-xs leading-none tabular-nums ${
                        isToday
                          ? 'font-bold text-emerald-600 dark:text-emerald-400'
                          : isSelected
                          ? 'font-bold text-slate-900 dark:text-white'
                          : 'text-slate-500 dark:text-slate-400'
                      }`}
                    >
                      {pt.label.slice(0, 2)}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400">
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-indigo-500" /> Dias úteis
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-violet-400" /> Fim de semana
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500" /> Hoje
            </span>
            {hasGoal && (
              <span className="inline-flex items-center gap-1.5">
                <span className="w-4 border-t-2 border-dashed border-amber-500" /> Meta diária
              </span>
            )}
          </div>
        </div>
      ) : (
        <div>
          <div className="w-full overflow-x-auto">
            <svg
              viewBox={`0 0 ${svgW} ${svgH}`}
              className="w-full h-52 min-w-[360px]"
              preserveAspectRatio="none"
            >
              <defs>
                <linearGradient id="salesAreaGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#4f46e5" stopOpacity="0.28" />
                  <stop offset="100%" stopColor="#4f46e5" stopOpacity="0.02" />
                </linearGradient>
              </defs>

              {/* Linhas de grade horizontais */}
              {[0.25, 0.5, 0.75, 1].map((frac) => {
                const y = padT + plotH * (1 - frac);
                return (
                  <line
                    key={frac}
                    x1={padL}
                    x2={svgW - padR}
                    y1={y}
                    y2={y}
                    stroke="currentColor"
                    className="text-slate-200 dark:text-slate-800"
                    strokeWidth="1"
                  />
                );
              })}

              {/* Área realizada */}
              <polygon points={realAreaPoints} fill="url(#salesAreaGrad)" />

              {/* Linha da Meta Acumulada */}
              {hasGoal && goalLinePoints && (
                <polyline
                  points={goalLinePoints}
                  fill="none"
                  stroke="#f59e0b"
                  strokeWidth="2.5"
                  strokeDasharray="6 4"
                />
              )}

              {/* Linha Realizado Acumulado */}
              <polyline
                points={realLinePoints}
                fill="none"
                stroke="#4f46e5"
                strokeWidth="3"
                strokeLinecap="round"
                strokeLinejoin="round"
              />

              {/* Pontos interativos */}
              {series.map((pt, i) => {
                const cx = getX(i);
                const cy = getY(pt.cumulative_real);
                const isSelected = activePoint?.date === pt.date;
                return (
                  <g key={pt.date}>
                    <circle
                      cx={cx}
                      cy={cy}
                      r={isSelected ? 5.5 : 3}
                      fill={isSelected ? '#10b981' : '#4f46e5'}
                      stroke="#ffffff"
                      strokeWidth="1.5"
                      className="cursor-pointer"
                      onClick={() => setSelectedIdx(i)}
                      onMouseEnter={() => setSelectedIdx(i)}
                    />
                  </g>
                );
              })}
            </svg>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 mt-2 pt-2 border-t border-slate-100 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400">
            <div className="flex items-center gap-4">
              <span className="inline-flex items-center gap-1.5">
                <span className="w-3.5 h-1 rounded bg-indigo-600" /> Realizado acumulado
              </span>
              {hasGoal && (
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-4 border-t-2 border-dashed border-amber-500" /> Meta acumulada ideal
                </span>
              )}
            </div>
            <span className="font-mono text-slate-600 dark:text-slate-300">
              Topo: {fmtCompactBRL(maxCumulative)}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
