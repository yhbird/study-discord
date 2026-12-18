BEGIN;

/*
 1. app_meta.maple_level_exp 테이블 생성 (2026-12-18, Gemini 4 Neon)
 - 메이플스토리 레벨별 다음 레벨 달성에 필요한 요구 경험치 메타데이터 저장
 - 299레벨 등 고레벨 구간 경험치가 1,700조(1.7e15) 이상이므로 BIGINT 사용
 */

CREATE TABLE IF NOT EXISTS app_meta.maple_level_exp (
    level         INT         PRIMARY KEY,
    required_exp  BIGINT      NOT NULL CHECK (required_exp > 0),
    patch_version VARCHAR(50),
    data_source   VARCHAR(20) DEFAULT 'manual',
    created_at    TIMESTAMPTZ DEFAULT now(),
    updated_at    TIMESTAMPTZ DEFAULT now()
);

COMMENT ON TABLE app_meta.maple_level_exp
    IS '메이플스토리 레벨별 레벨업 요구 경험치 메타데이터 (2026-12-18)';
COMMENT ON COLUMN app_meta.maple_level_exp.level         IS '현재 캐릭터 레벨';
COMMENT ON COLUMN app_meta.maple_level_exp.required_exp  IS '다음 레벨(level + 1)까지 필요한 경험치량';
COMMENT ON COLUMN app_meta.maple_level_exp.patch_version IS '기준 패치 버전';
COMMENT ON COLUMN app_meta.maple_level_exp.data_source   IS '데이터 적재 방식 (airflow, manual 등)';
COMMENT ON COLUMN app_meta.maple_level_exp.created_at    IS '데이터 등록 일시';
COMMENT ON COLUMN app_meta.maple_level_exp.updated_at    IS '데이터 수정 일시';

COMMIT;
