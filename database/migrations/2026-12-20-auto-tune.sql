-- Auto-tune: adds ml_model.modelParams, tuning_job and system_setting to an existing
-- emse database without touching its data. Run once, after a backup:
--   mysql.exe -u root -h 127.0.0.1 emse < database\migrations\2026-12-20-auto-tune.sql
USE emse;

ALTER TABLE ml_model
  ADD COLUMN modelParams JSON NULL
    COMMENT 'Settings the model was trained with (ml/params.py); NULL for versions before auto-tune'
    AFTER modelRandomSeed,
  MODIFY COLUMN modelAlgorithm CHAR(1) NOT NULL
    COMMENT 'X = XGBoost (serves predictions), R = Random Forest (baseline on masked data, evaluation only)';

-- ---------------------------------------------------------------------
-- TUNING_JOB: one row per Auto-tune run (kind A, background process) or
-- manual train (kind M). A subject's waiting result is its latest 'done' job;
-- applying activates the job's XGBoost. Candidate models stay inactive
-- ml_model versions until applied.
-- ---------------------------------------------------------------------
CREATE TABLE tuning_job (
  jobID              INT UNSIGNED  NOT NULL AUTO_INCREMENT,
  subID              INT UNSIGNED  NOT NULL,
  jobKind            CHAR(1)       NOT NULL COMMENT 'A = Auto-tune (background), M = manual train',
  jobState           VARCHAR(12)   NOT NULL,
  jobLevel           VARCHAR(10)   NULL COMMENT 'Auto-tune search level: quick, standard, thorough',
  jobProgressDone    INT UNSIGNED  NOT NULL DEFAULT 0,
  jobProgressTotal   INT UNSIGNED  NOT NULL DEFAULT 0,
  jobSecPerCandidate DECIMAL(8,3)  NULL COMMENT 'Measured seconds per candidate; feeds the time estimate',
  jobPid             INT           NULL,
  jobProcStart       BIGINT UNSIGNED NULL COMMENT 'Creation time of the worker process (Windows FILETIME): a reused PID never matches',
  jobTimeoutSec      INT UNSIGNED  NULL,
  jobDatasetIDs      JSON          NOT NULL,
  xgbModelID         INT UNSIGNED  NULL,
  rfModelID          INT UNSIGNED  NULL,
  jobSettings        JSON          NULL COMMENT 'Settings of the candidate models ({"xgb": {...}, "rf": {...}})',
  jobError           VARCHAR(255)  NULL,
  jobNote            VARCHAR(255)  NULL COMMENT 'datasets_changed = discard the result when the run finishes',
  userID             INT UNSIGNED  NOT NULL,
  jobStartedAt       DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  jobEndedAt         DATETIME      NULL,
  PRIMARY KEY (jobID),
  KEY ix_job_subject_time (subID, jobStartedAt),
  CONSTRAINT ck_job_kind CHECK (jobKind IN ('A', 'M')),
  CONSTRAINT ck_job_state CHECK (jobState IN ('running', 'done', 'failed', 'interrupted', 'applied', 'discarded')),
  CONSTRAINT fk_job_subject FOREIGN KEY (subID) REFERENCES subject (subID),
  CONSTRAINT fk_job_xgb FOREIGN KEY (xgbModelID) REFERENCES ml_model (modelID),
  CONSTRAINT fk_job_rf FOREIGN KEY (rfModelID) REFERENCES ml_model (modelID),
  CONSTRAINT fk_job_user FOREIGN KEY (userID) REFERENCES `user` (userID)
) ENGINE=InnoDB;

-- System-wide settings the server must read (e.g. autoTuneLevel).
CREATE TABLE system_setting (
  setKey       VARCHAR(50)  NOT NULL,
  setValue     VARCHAR(255) NOT NULL,
  userID       INT UNSIGNED NULL,
  setUpdatedAt DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (setKey),
  CONSTRAINT fk_setting_user FOREIGN KEY (userID) REFERENCES `user` (userID)
) ENGINE=InnoDB;
