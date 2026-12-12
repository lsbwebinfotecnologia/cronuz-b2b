export interface BranchMeta {
  id: number;
  nome: string;
  cod_empresa: number;
  cod_filial: number;
  locais: number[];
  is_default: boolean;
}

export interface LocalMeta {
  key: string;
  cod_empresa: number;
  cod_filial: number;
  cod_local: number;
  nom_local: string;
  branch_id: number;
  filial_nome: string;
}

export interface ConsignmentPermissions {
  can_fornecedores: boolean;
  can_clientes: boolean;
  can_exposicao: boolean;
  any_enabled: boolean;
  default_contract_type: 'C' | 'V' | 'E' | null;
}

export interface FiltersMetaResponse {
  branches: BranchMeta[];
  locais: LocalMeta[];
  editoras: string[];
  generos: string[];
  today: string;
  current_year_month: string;
  permissions: {
    can_view: boolean;
    can_edit_goals: boolean;
    can_edit_global_goal: boolean;
    is_restricted_branches: boolean;
  };
  consignment_permissions?: ConsignmentPermissions;
}

export type ConsignmentContractType = 'C' | 'V' | 'E';

export interface ConsignmentPartnerRow {
  cod_parceiro: number;
  nome: string;
  documento: string;
  valor_acertado: number;
  share_pct: number;
  qtd_acertos: number;
  qtd_exemplares: number;
  ticket_medio_acerto: number;
  desconto_medio_pct: number;
  ultimo_acerto_data: string | null;
  dias_sem_acerto: number | null;
  qtd_contratos_ativos: number;
  saldo_consignado_aberto_qtd: number;
  saldo_consignado_aberto_valor: number;
  taxa_giro_pct: number | null;
  valor_pago_recebido: number;
  valor_aberto: number;
  valor_vencido: number;
}

export interface ConsignmentRecentSettlement {
  cod_nf: number;
  nro_nf: string;
  data_acerto: string;
  cod_ctr: number;
  desc_ctr: string;
  filial_nome: string;
  cod_parceiro: number;
  parceiro_nome: string;
  qtd_exemplares: number;
  qtd_skus: number;
  valor_nf: number;
  desc_operacao: string;
  status_financeiro: string;
  status_financeiro_label: string;
  valor_pago_recebido: number;
  valor_aberto: number;
  valor_vencido: number;
}

export interface ConsignmentItemRow {
  cod_item: number;
  isbn: string;
  titulo: string;
  editora: string;
  genero?: string;
  parceiro_principal: string;
  qtd_acertos: number;
  qtd_parceiros: number;
  qtd_acertada: number;
  valor_acertado: number;
  share_pct: number;
  preco_medio: number;
  desconto_pct: number;
  saldo_consignado_aberto: number;
}

export interface ConsignmentMonthlyPoint {
  year_month: string;
  label: string;
  valor_acertado: number;
  qtd_acertos: number;
  qtd_exemplares: number;
}

export interface ConsignmentDashboardOverview {
  contract_type: ConsignmentContractType;
  contract_label: string;
  partner_label: string;
  partners_plural: string;
  fin_paid_label: string;
  period: {
    date_from: string;
    date_to: string;
    period_days: number;
  };
  kpis: {
    valor_acertado: number;
    qtd_acertos: number;
    qtd_exemplares: number;
    qtd_parceiros_acertados: number;
    qtd_contratos_ativos: number;
    ticket_medio_acerto: number;
    desconto_medio_pct: number;
    saldo_aberto_qtd: number;
    saldo_aberto_valor: number;
    taxa_giro_pct: number | null;
    financeiro: {
      valor_pago_recebido: number;
      valor_aberto: number;
      valor_vencido: number;
    };
    melhor_parceiro: {
      cod_parceiro: number;
      nome: string;
      valor_acertado: number;
      share_pct: number;
      qtd_acertos: number;
      qtd_exemplares: number;
      ultimo_acerto_data: string | null;
      taxa_giro_pct: number | null;
    } | null;
  };
  monthly_series: ConsignmentMonthlyPoint[];
  by_partner: ConsignmentPartnerRow[];
  recent_settlements: ConsignmentRecentSettlement[];
  by_item: ConsignmentItemRow[];
  meta: {
    elapsed_ms: number;
    from_cache: boolean;
    cache_age_seconds: number;
    branches_count: number;
    generated_at: string;
  };
}

export interface GoalMetrics {
  year_month: string;
  days_in_month: number;
  days_elapsed_month: number;
  days_remaining_month: number;
  period_days: number;
  is_mtd_or_full_month: boolean;
  goal_monthly: number;
  goal_period_target: number;
  expected_to_date: number;
  attainment_pct: number | null;
  period_attainment_pct: number | null;
  ideal_pacing_pct: number;
  pacing_delta_pct: number | null;
  projected_month_end: number | null;
  remaining_amount: number;
  current_daily_avg: number;
  required_daily_avg: number;
  status: 'ON_TRACK' | 'ATTENTION' | 'CRITICAL' | 'NO_GOAL';
  goal_source?: string;
  global_goal_configured?: number;
  sum_local_goals?: number;
  updated_by_name?: string | null;
  updated_at?: string | null;
}

export interface LocalRankingRow {
  key: string;
  branch_id: number;
  filial_nome: string;
  cod_empresa: number;
  cod_filial: number;
  cod_local: number;
  local_estoque: string;
  venda_bruta: number;
  venda_liquida: number;
  valor_devolvido: number;
  devolucao_pct: number;
  venda_liquida_real: number;
  share_pct: number;
  share_qtd_pct?: number;
  qtd_cupons: number;
  qtd_vendida: number;
  qtd_devolvida: number;
  qtd_liquida?: number;
  ticket_medio: number;
  pa: number;
  desconto_pct: number;
  custo_total: number;
  margem_estimada_valor: number;
  margem_estimada_pct: number | null;
  delta_prev_pct: number | null;
  prev_venda_liquida_real: number | null;
  today_venda_liquida_real: number;
  today_qtd_cupons: number;
  today_qtd_vendida: number;
  ultima_venda_em: string | null;
  no_sales_today: boolean;
  responsible_name: string | null;
  responsible_whatsapp: string | null;
  goal: GoalMetrics;
}

export interface PublisherRankingRow {
  editora: string;
  qtd_cupons: number;
  qtd_skus: number;
  qtd_vendida: number;
  qtd_devolvida: number;
  qtd_liquida: number;
  valor_bruto: number;
  valor_liquido: number;
  valor_devolvido: number;
  venda_liquida_real: number;
  share_pct: number;
  share_qtd_pct?: number;
  preco_medio: number;
  desconto_pct: number;
  custo_total: number;
  margem_estimada_valor: number;
  margem_estimada_pct: number | null;
}

export interface GenreRankingRow {
  genero: string;
  qtd_cupons: number;
  qtd_skus: number;
  qtd_vendida: number;
  qtd_devolvida: number;
  qtd_liquida: number;
  valor_bruto: number;
  valor_liquido: number;
  valor_devolvido: number;
  venda_liquida_real: number;
  share_pct: number;
  share_qtd_pct?: number;
  preco_medio: number;
  desconto_pct: number;
  custo_total: number;
  margem_estimada_valor: number;
  margem_estimada_pct: number | null;
}

export interface ItemRankingRow {
  cod_item: number;
  isbn: string;
  titulo: string;
  editora: string;
  genero?: string;
  qtd_cupons: number;
  qtd_locais: number;
  qtd_vendida: number;
  qtd_devolvida: number;
  qtd_liquida: number;
  valor_bruto: number;
  valor_liquido: number;
  valor_devolvido: number;
  venda_liquida_real: number;
  share_pct: number;
  share_qtd_pct?: number;
  preco_medio: number;
  desconto_pct: number;
  custo_unitario: number;
  custo_total: number;
  margem_estimada_valor: number;
  margem_estimada_pct: number | null;
  estoque_atual: number;
  media_vendas_dia: number;
  cobertura_dias: number | null;
  ruptura_status: 'RUPTURA' | 'CRITICO' | 'ATENCAO' | 'OK';
}

export interface DailySeriesPoint {
  date: string;
  label: string;
  weekday: number;
  venda_liquida_real: number;
  valor_devolvido: number;
  qtd_cupons: number;
  qtd_vendida: number;
  margem_pct: number | null;
  daily_goal: number;
  cumulative_real: number;
  cumulative_goal: number;
}

export interface DashboardAlert {
  type: 'NO_SALES_TODAY' | 'GOAL_CRITICAL' | 'HIGH_DISCOUNT' | 'STOCK_RUPTURE';
  severity: 'danger' | 'warning';
  title: string;
  detail: string;
  keys: string[];
}

export interface SalesDashboardOverview {
  period: {
    date_from: string;
    date_to: string;
    year_month: string;
    period_days: number;
    compare_mode: 'prev_period' | 'prev_year' | 'none';
    compare_label: string | null;
  };
  kpis: {
    venda_bruta: number;
    venda_liquida: number;
    valor_devolvido: number;
    devolucao_pct: number;
    venda_liquida_real: number;
    qtd_cupons: number;
    qtd_vendida: number;
    qtd_devolvida: number;
    qtd_liquida: number;
    ticket_medio: number;
    pa: number;
    desconto_pct: number;
    custo_total: number;
    margem_estimada_valor: number;
    margem_estimada_pct: number | null;
    custo_cobertura_pct: number;
    deltas: {
      venda_liquida_real_pct: number | null;
      qtd_cupons_pct: number | null;
      qtd_vendida_pct: number | null;
      ticket_medio_pct: number | null;
      pa_pct: number | null;
      desconto_pp: number | null;
      margem_pp: number | null;
    };
  };
  previous_period: {
    date_from: string;
    date_to: string;
    label: string;
    venda_liquida_real: number;
    qtd_cupons: number;
    qtd_vendida: number;
    ticket_medio: number;
    pa: number;
    desconto_pct: number;
    margem_pct: number | null;
  } | null;
  today_pulse: {
    date: string;
    venda_liquida_real: number;
    qtd_cupons: number;
    qtd_vendida: number;
    ticket_medio: number;
    pa: number;
    ultima_venda_em: string | null;
  };
  goal_summary: GoalMetrics;
  alerts: DashboardAlert[];
  daily_series: DailySeriesPoint[];
  by_local: LocalRankingRow[];
  by_genre: GenreRankingRow[];
  by_publisher: PublisherRankingRow[];
  by_item: ItemRankingRow[];
  meta: {
    sort_by?: 'value' | 'quantity';
    elapsed_ms: number;
    from_cache: boolean;
    cache_age_seconds: number;
    branches_count: number;
    locais_count: number;
    include_returns: boolean;
    generated_at: string;
  };
}

export interface GoalHistoryEntry {
  at: string;
  user_id?: number | null;
  user_name: string;
  user_email: string;
  old_goal: number;
  new_goal: number;
}

export interface LocalGoalItem {
  key: string;
  cod_empresa: number;
  cod_filial: number;
  cod_local: number;
  local_label: string;
  filial_nome: string;
  goal_amount: number;
  responsible_name: string;
  responsible_whatsapp: string;
  notes: string;
  updated_by_name: string | null;
  updated_by_email: string | null;
  updated_at: string | null;
  history: GoalHistoryEntry[];
}

export interface GoalsResponse {
  year_month: string;
  can_edit_global_goal: boolean;
  global_goal: {
    goal_amount: number;
    notes: string;
    updated_by_name: string | null;
    updated_by_email: string | null;
    updated_at: string | null;
    history: GoalHistoryEntry[];
  };
  sum_local_goals: number;
  locals: LocalGoalItem[];
}

// ── Formatadores ─────────────────────────────────────────────────────────────

export function fmtBRL(val: number | null | undefined): string {
  const n = Number(val ?? 0);
  return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

export function fmtCompactBRL(val: number | null | undefined): string {
  const n = Number(val ?? 0);
  const abs = Math.abs(n);
  if (abs >= 1_000_000) {
    return `R$ ${(n / 1_000_000).toLocaleString('pt-BR', { maximumFractionDigits: 2 })}M`;
  }
  if (abs >= 10_000) {
    return `R$ ${(n / 1_000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}k`;
  }
  return fmtBRL(n);
}

export function fmtInt(val: number | null | undefined): string {
  return Math.round(Number(val ?? 0)).toLocaleString('pt-BR');
}

export function fmtDec(val: number | null | undefined, digits = 2): string {
  return Number(val ?? 0).toLocaleString('pt-BR', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function fmtPct(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || Number.isNaN(val)) return '—';
  return `${Number(val).toLocaleString('pt-BR', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}%`;
}

export function fmtTimeShort(iso: string | null | undefined): string {
  if (!iso) return '—';
  const match = iso.match(/T(\d{2}:\d{2})/) || iso.match(/\s(\d{2}:\d{2})/);
  return match ? match[1] : iso.slice(11, 16) || '—';
}

export function fmtDateBR(iso: string | null | undefined): string {
  if (!iso || iso.length < 10) return '—';
  return `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)}`;
}

export function buildWhatsAppChargeMessage(
  row: LocalRankingRow,
  periodFrom: string,
  periodTo: string
): string {
  const saudacao = row.responsible_name ? `Olá ${row.responsible_name}!` : 'Olá!';
  const periodoTxt =
    periodFrom === periodTo
      ? fmtDateBR(periodFrom)
      : `${fmtDateBR(periodFrom)} a ${fmtDateBR(periodTo)}`;

  const lines: string[] = [
    `${saudacao} Resumo *${row.local_estoque}* (${periodoTxt}):`,
    `• *Venda Líquida:* ${fmtBRL(row.venda_liquida_real)} (${fmtInt(row.qtd_cupons)} cupons | ${fmtInt(row.qtd_vendida)} ex.)`,
    `• *Ticket Médio:* ${fmtBRL(row.ticket_medio)} | *PA:* ${fmtDec(row.pa, 2)} | *Desc. Médio:* ${fmtPct(row.desconto_pct, 1)}`,
  ];

  if (row.today_venda_liquida_real > 0) {
    lines.push(
      `• *Hoje:* ${fmtBRL(row.today_venda_liquida_real)} (${fmtInt(row.today_qtd_cupons)} cupons)`
    );
  } else {
    lines.push(`• *Hoje:* Sem faturamento registrado até o momento ⚠️`);
  }

  if (row.goal.goal_monthly > 0) {
    const att = row.goal.attainment_pct ?? 0;
    const ideal = row.goal.ideal_pacing_pct;
    lines.push(
      `• *Meta do Mês:* ${fmtBRL(row.goal.goal_monthly)} (${fmtPct(att, 1)} realizado vs ${fmtPct(ideal, 1)} ritmo ideal)`
    );
    if (row.goal.remaining_amount > 0 && row.goal.required_daily_avg > 0) {
      lines.push(
        `• *Ritmo p/ bater meta:* faltam ${fmtBRL(row.goal.remaining_amount)} (${fmtBRL(row.goal.required_daily_avg)}/dia)`
      );
    } else if (att >= 100) {
      lines.push(`• *Meta batida!* Parabéns à equipe! 🎯`);
    }
  }

  lines.push('Como está o movimento por aí? Vamos acompanhar de perto!');
  return lines.join('\n');
}

export function buildWhatsAppUrl(phone: string | null | undefined, message: string): string {
  const digits = (phone || '').replace(/\D+/g, '');
  const encoded = encodeURIComponent(message);
  if (digits.length >= 10) {
    const withCountry = digits.length <= 11 ? `55${digits}` : digits;
    return `https://wa.me/${withCountry}?text=${encoded}`;
  }
  return `https://wa.me/?text=${encoded}`;
}
