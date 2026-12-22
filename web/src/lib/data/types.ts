type Version = { schema_version: 1 };

export const domesticLeagueCodes = ["PL", "PD", "BL1", "SA", "FL1"] as const;
export type DomesticLeagueCode = (typeof domesticLeagueCodes)[number];
export const europeanCupCodes = ["CL", "EL", "ECL"] as const;
export type EuropeanCupCode = (typeof europeanCupCodes)[number];
export const leagueCodes = [
  ...domesticLeagueCodes,
  ...europeanCupCodes,
] as const;
export type LeagueCode = (typeof leagueCodes)[number];
export type CompetitionType = "league" | "european_cup";
type Side = "home" | "away";
type Score = Record<Side, number>;
type Probabilities = { home_win: number; draw: number; away_win: number };
type Player = { id: string; name: string };
type Localized<T> = Record<"en" | "kk" | "ru", T>;
export type ConfidenceTier = "low" | "medium" | "high";

export type ClubRef = {
  id: string;
  slug: string;
  name: string;
  short_name: string;
  primary_color: string;
};
type ClubProfile = ClubRef & { league: LeagueCode; aliases: string[] };

export type Fixture = {
  id: string;
  competition_id: LeagueCode;
  competition_type: CompetitionType;
  season: string;
  matchweek: number;
  kickoff_utc: string | null;
  venue: string | null;
  home: ClubRef;
  away: ClubRef;
} & (
  | { status: "finished"; result: Score }
  | {
      status: "scheduled" | "live" | "postponed" | "suspended" | "cancelled";
      result: null;
    }
);

type Preview = {
  predicted_score: Score;
  probabilities: Probabilities;
  confidence: number;
};

type Standing = {
  as_of: string;
  rank: number;
  played: number;
  wins: number;
  draws: number;
  losses: number;
  goals_for: number;
  goals_against: number;
  points: number;
};

type Time = { minute: number; added_time: number | null };
type MatchEvent = Time & { team: Side } & (
    | {
        type: "goal";
        player: Player | null;
        goal_type: "regular" | "penalty" | "own_goal" | "unknown";
      }
    | {
        type: "substitution";
        player_in: Player | null;
        player_out: Player | null;
      }
    | {
        type: "card";
        player: Player | null;
        card: "yellow" | "second_yellow" | "red" | "unknown";
      }
  );

type Coverage<T, Availability = "available" | "partial"> =
  | { availability: "unavailable"; values: null }
  | { availability: Availability; values: T[] };
type PlayerMetric = { player: Player; team: Side; value: number };
type Absences = Coverage<
  { player: Player; team: Side },
  "available" | "partial" | "estimated"
>;

type XI = {
  formation: string | null;
  players: {
    player: Player;
    position: "GK" | "DF" | "MF" | "FW" | null;
    line: number | null;
    slot: number | null;
    start_probability: number | null;
    form_rating: number | null;
  }[];
};

type Prediction = Preview & {
  generated_at: string;
  predicted_score_probability?: number;
  confidence_tier?: ConfidenceTier;
  top_scorelines: { score: Score; probability: number }[];
  expected_goals: Record<Side, number>;
  key_factors: { id: string; label: Localized<string> }[];
  why: Localized<string | null>;
  why_source?: Localized<"llm" | "template" | null>;
  predicted_scorers:
    (Time & { player: Player; team: Side; confidence: number })[] | null;
  lineup_status: "probable" | "confirmed" | null;
  lineups: Record<Side, XI | null>;
  data_gaps: (
    | "historical_form"
    | "standings"
    | "team_xg"
    | "shot_xg"
    | "player_xg"
    | "player_xa"
    | "injuries"
    | "suspensions"
    | "lineups"
    | "events"
  )[];
};

type Comparison = {
  outcome_hit: boolean;
  exact_score_hit: boolean;
  rps: number;
  brier: number;
  evaluated_at: string;
};

export type Match = Version &
  Fixture & {
    schema_minor_version?: 1;
    events: Coverage<MatchEvent>;
    observations: {
      shot_xg: Coverage<
        Omit<Time, "minute"> & {
          shot_id: string;
          team: Side;
          player: Player | null;
          minute: number | null;
          xg: number;
        }
      >;
      player_xg: Coverage<PlayerMetric>;
      player_xa: Coverage<PlayerMetric>;
      injuries: Absences;
      suspensions: Absences;
    };
    prediction: Prediction | null;
    prediction_vs_actual: Comparison | null;
  };

export type Accuracy = Version & {
  generated_at: string;
  evaluated_count: number;
  outcome_hit_rate: number | null;
  exact_score_hits: number;
  rps: number | null;
  brier: number | null;
  evaluated_predictions: (Comparison & {
    match_id: string;
    competition_id: LeagueCode;
    season: string;
    prediction_generated_at: string;
    predicted_score: Score;
    actual_score: Score;
    probabilities: Probabilities;
  })[];
};

type ModelMetrics = {
  outcome_accuracy: number;
  exact_score_top1_hit_rate: number;
  exact_score_top3_hit_rate: number;
  log_loss: number;
  rps: number;
  always_home_win_accuracy: number;
};

type BacktestGroup = { n: number; observed_hit_rate: number | null };

export type ModelCard = Version & {
  schema_minor_version: 1;
  generated_at: string;
  backtest_window: {
    start_date: string;
    end_date: string;
    seasons: string[];
    matches_evaluated: number;
  };
  headline_metrics: ModelMetrics;
  calibration_buckets: (BacktestGroup & {
    bucket_label: "<45" | "45-55" | "55-65" | "65-75" | ">=75";
    mean_predicted_probability: number | null;
  })[];
  confidence_tiers: Record<ConfidenceTier, BacktestGroup>;
  per_league: Record<DomesticLeagueCode, ModelMetrics & { n: number }>;
  scorer_minute_validated: boolean;
};

export type ExportData = {
  "model-card": ModelCard;
  meta: Version & {
    generated_at: string;
    freshness: Record<
      string,
      {
        status: "current" | "stale" | "unavailable";
        last_success_at: string | null;
        data_as_of: string | null;
      }
    >;
    model_version: string | null;
    prompt_version: string | null;
  };
  "clubs-index": Version & { clubs: ClubProfile[] };
  club: Version & {
    profile: ClubProfile;
    season: string;
    standing: Standing | null;
    last_5_form: ("W" | "D" | "L")[];
    next_fixtures: { fixture: Fixture; prediction_preview: Preview | null }[];
    recent_results: (Fixture & { status: "finished" })[];
  };
  match: Match;
  matchweek: Version & {
    competition_id: LeagueCode;
    competition_type: CompetitionType;
    season: string;
    matchweek: number;
    matches: Fixture[];
  };
  accuracy: Accuracy;
};

export type ExportKind = keyof ExportData;
