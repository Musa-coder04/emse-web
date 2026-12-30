-- Adds the Auto-tune tables
USE emse;

ALTER TABLE ml_model
  ADD COLUMN modelParams JSON NULL
    COMMENT 'Settings the model was trained with (ml/params.py); NULL for versions before auto-tune'
    AFTER modelRandomSeed,
  MODIFY COLUMN modelAlgorithm CHAR(1) NOT NULL
    COMMENT 'X = XGBoost (serves predictions), R = Random Forest (baseline on masked data, evaluation only)';

-- Auto-tune and training runs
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

-- System-wide settings
CREATE TABLE system_setting (
  setKey       VARCHAR(50)  NOT NULL,
  setValue     VARCHAR(255) NOT NULL,
  userID       INT UNSIGNED NULL,
  setUpdatedAt DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (setKey),
  CONSTRAINT fk_setting_user FOREIGN KEY (userID) REFERENCES `user` (userID)
) ENGINE=InnoDB;
