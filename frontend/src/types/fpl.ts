export interface FixturePill {
  gw: number;
  opponent: string;
  opponent_name: string;
  is_home: boolean;
  fdr: number;
}

export interface SquadPlayer {
  id: number;
  full_name: string;
  web_name: string;
  team_name?: string;
  team_short_name?: string;
  team_code?: number;
  position?: string;
  position_short: string;
  element_type?: number;
  price_million?: number;
  total_points?: number;
  event_points?: number;
  gw_points?: number;
  gw_minutes?: number | null;
  form?: number;
  xgi_per_90?: number;
  status?: string;
  chance_of_playing_next_round?: number | null;
  news?: string;
  next_fixtures?: FixturePill[];
  slot: number;
  is_starter: boolean;
  is_captain: boolean;
  is_vice_captain: boolean;
  multiplier: number;
}

export interface ChipUsed {
  name: string;
  event: number;
}

export interface ManagerSquad {
  manager_id: number;
  manager_name: string;
  team_name: string;
  current_event: number | null;
  latest_event?: number | null;
  started_event?: number | null;
  overall_points: number | null;
  overall_rank: number | null;
  event_points: number | null;
  transfer_cost?: number;
  free_transfers?: number;
  bank_million: number;
  team_value_million: number;
  active_chip: string | null;
  chips_used?: ChipUsed[];
  players: SquadPlayer[];
}

export interface ManagerSearchResult {
  manager_id: number;
  team_name: string;
  manager_name: string;
  overall_rank?: number | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  traceId?: string;
  feedback?: "up" | "down" | null;
  currentStepLabel?: string;
  isStreaming?: boolean;
}
