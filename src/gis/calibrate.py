"""
src/gis/calibrate.py

목적: 프록시 변수(풍향·파고·조석조류) → 실측 debris 회귀 캘리브레이션

파이프라인:
    1. 각 정점·시점에서 프록시 스코어 계산 (wind/wave/tide, 0~1)
    2. 2개월 윈도우 평균으로 debris 관측일과 매칭
    3. 선형회귀로 가중치 학습: debris_kg = w0 + w1·wind + w2·wave + w3·tide
    4. 지점별 LOOCV로 검증 (3개 지점 학습 → 남은 1개 예측)

⚠️  조정 필요 지점 (파일 다 당긴 후 확인):
    - STATIONS 딕셔너리: 4개 정점 좌표 + 해안선 법선(coast_normal_deg)
    - load_data() 함수: 실제 파일 경로 및 컬럼명
    - 시계열 데이터 스키마: (timestamp, 값) 형태 가정
"""

import numpy as np
import pandas as pd
from datetime import timedelta
from pathlib import Path
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score


# ============================================================
# 설정
# ============================================================

# ⚠️ 4개 정점 정보 채우기 (좌표 + 해안선 법선 방향)
# coast_normal_deg: 해안선에서 바다 쪽을 향하는 법선 방향 (0=북, 90=동, 180=남, 270=서)
# 예시) 김녕리는 북쪽 해안 → 법선이 북쪽을 향함 → 0도 근처
# 좌표 출처: src/analysis/join_debris_ocean_data.py 의 DEBRIS_SITE_COORDS
# (MEIS 지도 마커 + Google Places, 2026-07-05 갱신). 차귀도는 섬이 아니라
# 맞은편 마을 자구내포구 기준.
# coast_normal_deg: 해안선에서 바다 쪽 법선 방향(0=북,90=동,180=남,270=서).
#   각 정점의 해안 방위를 기준으로 한 추정값 → 실지형 확인 후 미세조정 권장.
STATIONS = {
    "김녕리": {"lat": 33.5588, "lon": 126.7543, "coast_normal_deg": 20},    # 북동 해안 → 북북동
    "사계리": {"lat": 33.2231, "lon": 126.2975, "coast_normal_deg": 200},   # 남서 해안 → 남남서
    "차귀도": {"lat": 33.3092, "lon": 126.1654, "coast_normal_deg": 270},   # 서 해안 → 서
    "위미": {"lat": 33.2747, "lon": 126.6598, "coast_normal_deg": 180},     # 남 해안 → 남
}

# debris 관측 주기 (2개월)
WINDOW_DAYS = 60

# 프록시 정규화 saturation 값 (이 값 이상이면 스코어 = 1)
WIND_SPEED_SAT = 15.0    # m/s
WAVE_HEIGHT_SAT = 3.0    # m
TIDE_SPEED_SAT = 1.5     # m/s


# ============================================================
# 프록시 스코어 계산 (모두 0~1 정규화)
# ============================================================

def _angle_diff(dir1_deg, dir2_deg):
    """두 방향의 최소 각도차 (0~180)."""
    diff = np.abs(dir1_deg - dir2_deg) % 360
    return np.where(diff > 180, 360 - diff, diff)


def wind_score(wind_dir_deg, wind_speed_ms, coast_normal_deg):
    """
    풍향이 해안 법선과 가까울수록(정면으로 불수록) ↑, 강할수록 ↑.
    반대 방향(육→해) 바람은 0.
    """
    ang = _angle_diff(wind_dir_deg, coast_normal_deg)
    directional = np.clip(np.cos(np.radians(ang)), 0, 1)
    speed_norm = np.clip(np.asarray(wind_speed_ms) / WIND_SPEED_SAT, 0, 1)
    return directional * speed_norm


def wave_score(wave_height_m):
    """파고가 클수록 debris를 육상으로 밀어붙임."""
    return np.clip(np.asarray(wave_height_m) / WAVE_HEIGHT_SAT, 0, 1)


def tide_score(current_speed_ms, current_dir_deg, coast_normal_deg):
    """조석 조류가 해안 방향일 때 debris 유입 기여."""
    ang = _angle_diff(current_dir_deg, coast_normal_deg)
    directional = np.clip(np.cos(np.radians(ang)), 0, 1)
    speed_norm = np.clip(np.asarray(current_speed_ms) / TIDE_SPEED_SAT, 0, 1)
    return directional * speed_norm


# ============================================================
# 2개월 윈도우 집계 (단순 평균, 로그변환 없음)
# ============================================================

def aggregate_window(ts_df, end_date, value_col, window_days=WINDOW_DAYS):
    """
    관측 종료일 기준 window_days 이전까지의 시계열 값 단순 평균.
    
    ts_df: DataFrame with 'timestamp' + value_col
    end_date: datetime, 관측 종료일
    Returns: float (윈도우 내 데이터 없으면 np.nan)
    """
    start_date = pd.Timestamp(end_date) - timedelta(days=window_days)
    end_date = pd.Timestamp(end_date)
    mask = (ts_df["timestamp"] >= start_date) & (ts_df["timestamp"] <= end_date)
    window = ts_df.loc[mask, value_col]
    return window.mean() if len(window) > 0 else np.nan


# ============================================================
# 특징 테이블 생성: [station, obs_date, wind, wave, tide, debris_kg]
# ============================================================

def build_features(debris_df, wind_ts, wave_ts, tide_ts, stations=STATIONS):
    """
    debris_df: DataFrame [station, obs_date, debris_kg]
    wind_ts:   dict {station: DataFrame[timestamp, wind_dir, wind_speed]}
    wave_ts:   dict {station: DataFrame[timestamp, wave_height]}
    tide_ts:   dict {station: DataFrame[timestamp, current_speed, current_dir]}
    """
    rows = []
    
    for _, row in debris_df.iterrows():
        station = row["station"]
        obs_date = pd.Timestamp(row["obs_date"])
        coast_normal = stations[station]["coast_normal_deg"]
        
        if coast_normal is None:
            raise ValueError(f"{station}의 coast_normal_deg 값을 STATIONS에 채우세요.")
        
        # -- wind 프록시 --
        w_df = wind_ts[station].copy()
        w_df["score"] = wind_score(w_df["wind_dir"], w_df["wind_speed"], coast_normal)
        wind_val = aggregate_window(w_df, obs_date, "score")
        
        # -- wave 프록시 --
        v_df = wave_ts[station].copy()
        v_df["score"] = wave_score(v_df["wave_height"])
        wave_val = aggregate_window(v_df, obs_date, "score")
        
        # -- tide 프록시 --
        t_df = tide_ts[station].copy()
        t_df["score"] = tide_score(t_df["current_speed"], t_df["current_dir"], coast_normal)
        tide_val = aggregate_window(t_df, obs_date, "score")
        
        # 하나라도 NaN이면 스킵
        if np.isnan([wind_val, wave_val, tide_val]).any():
            continue
        
        rows.append({
            "station": station,
            "obs_date": obs_date,
            "wind": wind_val,
            "wave": wave_val,
            "tide": tide_val,
            "debris_kg": row["debris_kg"],
        })
    
    return pd.DataFrame(rows)


# ============================================================
# 회귀 학습
# ============================================================

def fit_calibration(features_df, target_col="debris_kg"):
    """
    선형회귀: debris_kg = w0 + w1·wind + w2·wave + w3·tide
    """
    X = features_df[["wind", "wave", "tide"]].values
    y = features_df[target_col].values
    
    model = LinearRegression()
    model.fit(X, y)
    
    weights = {
        "w0_intercept": float(model.intercept_),
        "w1_wind": float(model.coef_[0]),
        "w2_wave": float(model.coef_[1]),
        "w3_tide": float(model.coef_[2]),
    }
    
    y_pred = model.predict(X)
    metrics = {
        "n": len(y),
        "r2_train": float(r2_score(y, y_pred)),
        "mae_train": float(mean_absolute_error(y, y_pred)),
    }
    
    return model, weights, metrics


# ============================================================
# 지점별 LOOCV
# ============================================================

def loocv_by_station(features_df, target_col="debris_kg"):
    """
    각 지점을 한 번씩 홀드아웃하여 검증.
    Returns: (지점별 결과 dict, 전체 평균 MAE)
    """
    stations = features_df["station"].unique()
    results = {}
    
    for holdout in stations:
        train = features_df[features_df["station"] != holdout]
        test = features_df[features_df["station"] == holdout]
        
        if len(test) == 0:
            continue
        
        X_train = train[["wind", "wave", "tide"]].values
        y_train = train[target_col].values
        X_test = test[["wind", "wave", "tide"]].values
        y_test = test[target_col].values
        
        model = LinearRegression()
        model.fit(X_train, y_train)
        y_pred = model.predict(X_test)
        
        results[holdout] = {
            "n_test": len(y_test),
            "mae": float(mean_absolute_error(y_test, y_pred)),
            "r2": float(r2_score(y_test, y_pred)) if len(y_test) > 1 else np.nan,
        }
    
    overall_mae = np.mean([r["mae"] for r in results.values()])
    return results, float(overall_mae)


# ============================================================
# 메인 실행
# ============================================================

def load_data():
    """
    ⚠️ 실제 데이터 로딩 로직으로 교체 필요.
    기존 src/analysis/load_historical_wave.py, load_historical_tide.py 등
    참고해서 다음 형식으로 리턴:
    
    Returns:
        debris_df: DataFrame with columns [station, obs_date, debris_kg]
        wind_ts:   dict {station: DataFrame[timestamp, wind_dir, wind_speed]}
        wave_ts:   dict {station: DataFrame[timestamp, wave_height]}
        tide_ts:   dict {station: DataFrame[timestamp, current_speed, current_dir]}
    """
    raise NotImplementedError(
        "load_data()를 프로젝트 데이터 경로에 맞게 구현하세요. "
        "기존 src/analysis/load_historical_*.py 함수 재활용 가능."
    )


def main():
    print("[1/4] 데이터 로딩...")
    debris_df, wind_ts, wave_ts, tide_ts = load_data()
    print(f"  debris 관측: {len(debris_df)}건, 지점: {debris_df['station'].unique().tolist()}")
    
    print("[2/4] 특징 테이블 생성 (2개월 윈도우 집계)...")
    features = build_features(debris_df, wind_ts, wave_ts, tide_ts)
    print(f"  매칭된 관측치: {len(features)}건")
    print(features.groupby("station").size())
    
    print("[3/4] 회귀 학습...")
    model, weights, metrics = fit_calibration(features)
    print(f"  가중치: {weights}")
    print(f"  학습 성능: R²={metrics['r2_train']:.3f}, MAE={metrics['mae_train']:.1f} kg, n={metrics['n']}")
    
    print("[4/4] 지점별 LOOCV...")
    loocv_results, overall_mae = loocv_by_station(features)
    for st, r in loocv_results.items():
        print(f"  {st}: MAE={r['mae']:.1f} kg (n={r['n_test']}, R²={r['r2']:.3f})")
    print(f"  전체 평균 MAE: {overall_mae:.1f} kg")
    
    # 결과 저장
    out_dir = Path("outputs")
    out_dir.mkdir(exist_ok=True)
    features.to_csv(out_dir / "calibration_features.csv", index=False)
    pd.DataFrame([weights]).to_csv(out_dir / "calibration_weights.csv", index=False)
    print(f"\n결과 저장: {out_dir}/calibration_features.csv, calibration_weights.csv")
    
    return model, weights, metrics, loocv_results


if __name__ == "__main__":
    main()
