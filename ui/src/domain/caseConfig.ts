/**
 * 算例配置文件的形状（06_配套文件/*.json）。
 * 只声明前端会读的字段；配置里的下划线开头的说明键原样保留，不逐个声明。
 */

export interface RoutingDef {
  id: string
  name?: string
  short_name?: string
  origin: number
  terminus: number
  origin_name?: string
  terminus_name?: string
  /** 交路周期，运行图还原用 */
  cycle_time_min: number
  [k: string]: unknown
}

export interface DepotDef {
  id: string
  name?: string
  station?: number
  station_name?: string
  /** 出库提前期。四份算例里都是 null，即按 0 步求解 */
  tau_steps?: number | null
  tau_min?: number | null
  /** 出段能力，列/h */
  u_max_tph?: number
  fleet_size?: number
  [k: string]: unknown
}

export interface CaseConfig {
  meta: { case_id: string; line_name: string; [k: string]: unknown }
  line: {
    stations: string[]
    total_length_km?: number
    section_length_km?: number[]
    run_time_min?: number[]
    dwell_time_s?: number[]
    /** 最小行车间隔（秒）：共线段 shared、非共线段 exclusive，以及哪些区间是共线段 */
    min_headway_s?: { shared?: number; exclusive?: number; shared_sections?: number[] }
    /** 列车定员 */
    capacity_pax: number
    capacity_max_pax?: number
    [k: string]: unknown
  }
  routings: RoutingDef[]
  depots: DepotDef[]
  scenario: {
    peaks: string[]
    /** 时段步长 */
    decision_period_min: number
    horizon_steps: number
    max_fleet_total?: number
    weights?: Record<string, number>
    reprep_steps?: number
    crowding_rho_lower?: number
    crowding_rho_upper?: number
    /** 各车场初始的准备中车底 */
    preparing_per_depot?: Record<string, number>
    /** 各车场初始的整备中车底 */
    maintaining_per_depot?: Record<string, number>
    [k: string]: unknown
  }
  demand: {
    peaks?: Record<string, { peak_section_flow_target?: number; [k: string]: unknown }>
    [k: string]: unknown
  }
  [k: string]: unknown
}
