-- =====================================================================
-- EMSE: Explainable Multi-Class Student Performance Prediction
--       to Support Early Intervention
-- schema.sql
--
-- Target : MySQL 8.0.16+ (CHECK constraints are only enforced from 8.0.16)
-- Run    : mysql -u <user> -p < schema.sql
-- Rebuild: DROP DATABASE emse; then run this file again.
--
-- Naming : camelCase columns prefixed by entity (userEmail, enrFinalMark).
--          A foreign key keeps the parent's key name (userID, offerID, subID,
--          dsID, modelID) except where a table has a named role:
--          lectUserID (lecturer of an offering), uploadedBy (admin who made a
--          dataset), harvestedDsID (dataset an enrollment was harvested into).
--
-- Codes  : categorical values are stored as one letter or digit; the
--          readable label is applied in the application. Every code column
--          has a CHECK so nothing outside the list can be stored.
--            userRole       S = student   L = lecturer   A = admin
--            dsSource       C = CSV upload   H = harvest
--            subAssessType  E = final exam + coursework   C = coursework only
--            enrStatus      O = ongoing   W = withdrawn   C = complete
--            modelAlgorithm X = XGBoost   R = Random Forest
--            predTier       0 = At Risk   1 = Monitor   2 = On Track
--                           (same as the class index the models output;
--                            final mark 0-9 -> 0, 10-14 -> 1, 15-20 -> 2)
--            enrActivities / recActivities   1 = yes   0 = no
--            userIsActive   1 = active   0 = disabled
-- =====================================================================

CREATE DATABASE IF NOT EXISTS emse
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
USE emse;

-- ---------------------------------------------------------------------
-- USER and its subtypes
-- Partial disjoint specialization: S = student, L = lecturer, A = admin.
-- Admin has no subtype table; userRole = 'A' is the whole subtype.
-- The composite FK (userID, userRole) makes a student row impossible for
-- a lecturer's user row, and vice versa.
-- NOTE: MySQL forbids ON DELETE/ON UPDATE actions on columns used in CHECK
-- constraints, so the subtype FKs use the default (no action).
-- ---------------------------------------------------------------------
CREATE TABLE `user` (
  userID                 INT UNSIGNED NOT NULL AUTO_INCREMENT,
  userEmail              VARCHAR(254) NOT NULL,
  userFullName           VARCHAR(100) NOT NULL
    COMMENT 'Display name shown in the UI; must not be copied into dataset_record, predInputsSnapshot or logDetail',
  userPasswordHash       VARCHAR(255) NOT NULL,
  userMustChangePassword BOOLEAN      NOT NULL DEFAULT TRUE
    COMMENT '1 = must set a new password at next login, 0 = already changed',
  userRole               CHAR(1)      NOT NULL
    COMMENT 'S = student, L = lecturer, A = admin',
  userIsActive           BOOLEAN      NOT NULL DEFAULT TRUE
    COMMENT '1 = active, 0 = disabled by admin (login blocked, history kept); replaces deleting accounts',
  PRIMARY KEY (userID),
  UNIQUE KEY uq_user_email (userEmail),
  UNIQUE KEY uq_user_id_role (userID, userRole),
  CONSTRAINT ck_user_role CHECK (userRole IN ('S', 'L', 'A'))
) ENGINE=InnoDB;

CREATE TABLE student (
  userID   INT UNSIGNED NOT NULL,
  userRole CHAR(1)      NOT NULL DEFAULT 'S'
    COMMENT 'Always S (student); copy of user.userRole so the composite FK can match it',
  studNo   VARCHAR(20)  NOT NULL,
  PRIMARY KEY (userID),
  UNIQUE KEY uq_student_no (studNo),
  CONSTRAINT ck_student_role CHECK (userRole = 'S'),
  CONSTRAINT fk_student_user
    FOREIGN KEY (userID, userRole) REFERENCES `user` (userID, userRole)
) ENGINE=InnoDB;

CREATE TABLE lecturer (
  userID   INT UNSIGNED NOT NULL,
  userRole CHAR(1)      NOT NULL DEFAULT 'L'
    COMMENT 'Always L (lecturer); copy of user.userRole so the composite FK can match it',
  lectNo   VARCHAR(20)  NOT NULL,
  PRIMARY KEY (userID),
  UNIQUE KEY uq_lecturer_no (lectNo),
  CONSTRAINT ck_lecturer_role CHECK (userRole = 'L'),
  CONSTRAINT fk_lecturer_user
    FOREIGN KEY (userID, userRole) REFERENCES `user` (userID, userRole)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- AUDIT_LOG: who did what, to which entity, when, with old/new values.
-- logEntityID is a string because composite keys (enrollment) are logged
-- as 'userID|offerID'. Not a real FK, so it is not drawn as a line.
-- Lecturer upload history is read from here: logAction = UPLOAD_CARRY_MARKS,
-- logEntityType = subject_offering, logEntityID = offerID, and logDetail =
--   {"fileName": "...", "rowsAccepted": n, "rowsRejected": n}
-- ---------------------------------------------------------------------
CREATE TABLE audit_log (
  logID         BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  userID        INT UNSIGNED    NOT NULL,
  logAction     VARCHAR(50)     NOT NULL,
  logEntityType VARCHAR(30)     NULL,
  logEntityID   VARCHAR(100)    NULL
    COMMENT 'Key of the changed row; composite keys written as userID|offerID',
  logDetail     JSON            NULL
    COMMENT 'JSON detail. logAction UPLOAD_CARRY_MARKS (lecturer upload): {"fileName": "...", "rowsAccepted": n, "rowsRejected": n}; the offering goes in logEntityType (subject_offering) and logEntityID (offerID), not in the JSON. Other actions: old and new values.',
  logCreatedAt  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (logID),
  KEY ix_audit_user_time (userID, logCreatedAt),
  KEY ix_audit_entity (logEntityType, logEntityID),
  CONSTRAINT fk_audit_user FOREIGN KEY (userID) REFERENCES `user` (userID)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- SUBJECT
-- subNumSlots is locked once carry marks or a model exist (trigger below).
-- cmSlot <= subNumSlots is checked in the application and by the
-- carry_mark and subject_slot triggers below.
-- If the meaning of a slot changes, create a NEW subject (new model).
-- ---------------------------------------------------------------------
CREATE TABLE subject (
  subID       INT UNSIGNED     NOT NULL AUTO_INCREMENT,
  subCode     VARCHAR(20)      NOT NULL,
  subName     VARCHAR(150)     NOT NULL,
  subNumSlots TINYINT UNSIGNED NOT NULL
    COMMENT 'Number of carry-mark slots (1-5); locked once marks or a model exist',
  subAssessType CHAR(1)      NOT NULL DEFAULT 'E'
    COMMENT 'E = final exam + coursework, C = coursework only (no prediction at the last checkpoint: the carry marks already settle the result)',
  subFinalMax DECIMAL(5,2)     NOT NULL DEFAULT 100.00
    COMMENT 'Final mark maximum (above 0, up to 999.99); final marks are stored out of it. Locked once a final mark exists',
  PRIMARY KEY (subID),
  UNIQUE KEY uq_subject_code (subCode),
  CONSTRAINT ck_subject_slots CHECK (subNumSlots BETWEEN 1 AND 5),
  CONSTRAINT ck_subject_assess CHECK (subAssessType IN ('E', 'C')),
  CONSTRAINT ck_subject_final_max CHECK (subFinalMax > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- SUBJECT_SLOT: maximum score of each carry-mark slot of a subject, set by
-- an admin. Weak entity of SUBJECT, partial key cmSlot.
-- No row = the default maximum of 20.
-- Carry marks are stored as entered (out of slotMax). The application
-- rescales them to 0-20 (mark / slotMax * 20) before a prediction and
-- when harvesting into dataset_record, so the model always sees 0-20.
-- Triggers below: cmSlot <= subNumSlots, and slotMax is locked once any
-- carry mark exists in that slot (a new max would reinterpret old marks).
-- ---------------------------------------------------------------------
CREATE TABLE subject_slot (
  subID   INT UNSIGNED     NOT NULL,
  cmSlot  TINYINT UNSIGNED NOT NULL
    COMMENT 'Carry-mark number 1-5 (CM1..CM5)',
  slotMax DECIMAL(5,2)     NOT NULL DEFAULT 20.00
    COMMENT 'Maximum score of this slot (above 0, up to 100); no row means 20',
  PRIMARY KEY (subID, cmSlot),
  CONSTRAINT ck_slot_no CHECK (cmSlot BETWEEN 1 AND 5),
  CONSTRAINT ck_slot_max CHECK (slotMax > 0 AND slotMax <= 100),
  CONSTRAINT fk_slot_subject FOREIGN KEY (subID) REFERENCES subject (subID)
    ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- DATASET and DATASET_RECORD
-- A dataset is a frozen snapshot: CSV upload or manual harvest.
-- Dataset records are de-identified (no student or lecturer link).
-- uploadedBy is the admin who uploaded the CSV or triggered the harvest.
-- dsRowCount is written once when the dataset is created.
-- UNIQUE (dsID, subID) lets ml_model prove its dataset belongs to the
-- same subject.
-- UNIQUE (subID, dsFileHash) rejects the same CSV uploaded twice
-- (harvest datasets have a NULL hash, and NULLs do not collide).
-- dsFileName is the display name for the admin upload list. It is not an
-- identity (the hash is); store a sanitized base name, not a path.
-- dsIsRetired is how an old dataset is "removed" once a model trained on
-- it was put into use (it can no longer be deleted; unapplied trial models
-- do not block deletion): retraining skips it, while the
-- models already trained on it keep pointing at it. It can be restored.
-- ---------------------------------------------------------------------
CREATE TABLE dataset (
  dsID        INT UNSIGNED NOT NULL AUTO_INCREMENT,
  subID       INT UNSIGNED NOT NULL,
  uploadedBy  INT UNSIGNED NOT NULL
    COMMENT 'Admin who uploaded the CSV or triggered the harvest',
  dsSource    CHAR(1)      NOT NULL
    COMMENT 'C = CSV upload, H = harvest of finished enrollments',
  dsFileName  VARCHAR(255) NULL
    COMMENT 'Original CSV file name shown in the upload list; required when C, NULL when H',
  dsFileHash  CHAR(64)     NULL,
  dsRowCount  INT UNSIGNED NOT NULL DEFAULT 0,
  dsIsRetired BOOLEAN      NOT NULL DEFAULT FALSE
    COMMENT 'Retired: left out of later training; kept as evidence for models already trained on it',
  dsCreatedAt DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (dsID),
  UNIQUE KEY uq_dataset_id_subject (dsID, subID),
  UNIQUE KEY uq_dataset_subject_hash (subID, dsFileHash),
  CONSTRAINT ck_dataset_source CHECK (dsSource IN ('C', 'H')),
  CONSTRAINT ck_dataset_hash CHECK (
       (dsSource = 'C' AND dsFileHash IS NOT NULL)
    OR (dsSource = 'H' AND dsFileHash IS NULL)),
  CONSTRAINT ck_dataset_filename CHECK (
       (dsSource = 'C' AND dsFileName IS NOT NULL)
    OR (dsSource = 'H' AND dsFileName IS NULL)),
  CONSTRAINT fk_dataset_subject  FOREIGN KEY (subID)      REFERENCES subject (subID),
  CONSTRAINT fk_dataset_uploader FOREIGN KEY (uploadedBy) REFERENCES `user` (userID)
) ENGINE=InnoDB;

-- CM1 is mandatory, so recCm1 is NOT NULL; CM2-CM5 may be NULL (missing).
-- Every recCm is on the 0-20 scale: harvest rescales raw carry marks by
-- their slot maximum, and uploaded training CSVs must already be 0-20.
CREATE TABLE dataset_record (
  dsID            INT UNSIGNED      NOT NULL,
  recNo           INT UNSIGNED      NOT NULL,
  recCm1          DECIMAL(4,2)      NOT NULL,
  recCm2          DECIMAL(4,2)      NULL,
  recCm3          DECIMAL(4,2)      NULL,
  recCm4          DECIMAL(4,2)      NULL,
  recCm5          DECIMAL(4,2)      NULL,
  recAbsences     SMALLINT UNSIGNED NULL,
  recStudyTime    TINYINT UNSIGNED  NULL,
  recPastFailures TINYINT UNSIGNED  NULL,
  recActivities   TINYINT UNSIGNED  NULL
    COMMENT '1 = yes, 0 = no',
  recFinalMark    DECIMAL(4,2)      NOT NULL,
  PRIMARY KEY (dsID, recNo),
  CONSTRAINT ck_rec_marks CHECK (
        recCm1 BETWEEN 0 AND 20
    AND recCm2 BETWEEN 0 AND 20
    AND recCm3 BETWEEN 0 AND 20
    AND recCm4 BETWEEN 0 AND 20
    AND recCm5 BETWEEN 0 AND 20
    AND recFinalMark BETWEEN 0 AND 20),
  CONSTRAINT ck_rec_activities CHECK (recActivities IN (0, 1)),
  CONSTRAINT fk_rec_dataset
    FOREIGN KEY (dsID) REFERENCES dataset (dsID) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- SUBJECT_OFFERING: one class (group) of a subject in a semester.
-- An admin creates it. At most one lecturer per class: the admin assigns
-- one, or leaves it NULL so a lecturer can claim it. A lecturer may teach
-- several groups of the same subject in the same semester. A lecturer can
-- release a class only while it has no enrollments; after that only an
-- admin reassigns it (application rules).
-- ---------------------------------------------------------------------
CREATE TABLE subject_offering (
  offerID       INT UNSIGNED NOT NULL AUTO_INCREMENT,
  subID         INT UNSIGNED NOT NULL,
  lectUserID    INT UNSIGNED NULL
    COMMENT 'userID of the lecturer teaching this class; NULL = not claimed yet',
  offerSemester VARCHAR(20)  NOT NULL,
  offerGroup    VARCHAR(20)  NOT NULL
    COMMENT 'Class group within the subject and semester, e.g. CS2405A',
  offerClosedAt DATETIME     NULL
    COMMENT 'When the class was closed (read-only, kept as history); NULL = open. Closing needs every enrollment withdrawn or complete',
  PRIMARY KEY (offerID),
  UNIQUE KEY uq_offering (subID, offerSemester, offerGroup),
  KEY ix_offering_lecturer (lectUserID),
  CONSTRAINT fk_offering_subject  FOREIGN KEY (subID)      REFERENCES subject (subID),
  CONSTRAINT fk_offering_lecturer FOREIGN KEY (lectUserID) REFERENCES lecturer (userID)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- ENROLLMENT: student x offering. userID is the student's user ID.
-- enrStatus: O = ongoing, W = withdrawn, C = complete. Complete always
-- means the final mark is entered, and only complete has one
-- (ck_enr_status); the application sets C when the final mark is saved.
-- harvestedDsID: the dataset this enrollment was harvested into
-- (NULL = not harvested yet). At most one harvest per enrollment.
-- Dropping a dataset frees its enrollments (SET NULL) for re-harvest.
-- enrActivities: 1 = takes part in extra-curricular activities, 0 = does not.
-- ---------------------------------------------------------------------
CREATE TABLE enrollment (
  userID          INT UNSIGNED      NOT NULL,
  offerID         INT UNSIGNED      NOT NULL,
  enrAbsences     SMALLINT UNSIGNED NULL,
  enrStudyTime    TINYINT UNSIGNED  NULL,
  enrPastFailures TINYINT UNSIGNED  NULL,
  enrActivities   TINYINT UNSIGNED  NULL
    COMMENT '1 = takes part in extra-curricular activities, 0 = does not',
  enrFinalMark    DECIMAL(5,2)      NULL
    COMMENT 'Actual final mark as typed, 0 to subject.subFinalMax (trigger); NOT NULL means the record is complete',
  enrStatus       CHAR(1)           NOT NULL DEFAULT 'O'
    COMMENT 'O = ongoing, W = withdrawn, C = complete (final mark entered)',
  harvestedDsID   INT UNSIGNED      NULL
    COMMENT 'Dataset this enrollment was harvested into; NULL = not harvested yet',
  PRIMARY KEY (userID, offerID),
  KEY ix_enrollment_offering (offerID),
  KEY ix_enrollment_harvest (harvestedDsID),
  CONSTRAINT ck_enr_final CHECK (enrFinalMark >= 0),
  CONSTRAINT ck_enr_activities CHECK (enrActivities IN (0, 1)),
  CONSTRAINT ck_enr_status CHECK (
       (enrStatus = 'C' AND enrFinalMark IS NOT NULL)
    OR (enrStatus IN ('O', 'W') AND enrFinalMark IS NULL)),
  CONSTRAINT fk_enr_student  FOREIGN KEY (userID)  REFERENCES student (userID),
  CONSTRAINT fk_enr_offering FOREIGN KEY (offerID) REFERENCES subject_offering (offerID),
  CONSTRAINT fk_enr_harvest  FOREIGN KEY (harvestedDsID) REFERENCES dataset (dsID)
    ON DELETE SET NULL
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- CARRY_MARK: a missing slot means no row. CM1 before CM2-CM5 is an
-- application rule. cmMark is the raw mark out of the slot's maximum
-- (subject_slot.slotMax, default 20); trigger trg_carry_mark_max_* rejects
-- a mark above it or a slot beyond subNumSlots.
-- ---------------------------------------------------------------------
CREATE TABLE carry_mark (
  userID  INT UNSIGNED     NOT NULL,
  offerID INT UNSIGNED     NOT NULL,
  cmSlot  TINYINT UNSIGNED NOT NULL
    COMMENT 'Carry-mark number 1-5 (CM1..CM5); also the checkpoint it triggers',
  cmMark  DECIMAL(5,2)     NOT NULL
    COMMENT 'Raw mark, 0 to the slot maximum (subject_slot.slotMax, default 20)',
  PRIMARY KEY (userID, offerID, cmSlot),
  CONSTRAINT ck_cm_slot CHECK (cmSlot BETWEEN 1 AND 5),
  CONSTRAINT ck_cm_mark CHECK (cmMark BETWEEN 0 AND 100),
  CONSTRAINT fk_cm_enrollment FOREIGN KEY (userID, offerID)
    REFERENCES enrollment (userID, offerID) ON DELETE CASCADE
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- ML_MODEL
-- Composite FK (dsID, subID) forces the model's subject to equal its
-- dataset's subject. modelActiveKey is 1 when active, NULL otherwise, so
-- the unique key allows only one active model per (subject, algorithm).
-- Serving rule: only XGBoost ('X') may be active, so only XGBoost serves
-- predictions. Random Forest ('R') is the baseline, trained on the same
-- masked data as XGBoost, and is
-- used for evaluation only (ck_model_serving). Together with the unique
-- key this means at most one active XGBoost model per subject.
-- ---------------------------------------------------------------------
CREATE TABLE ml_model (
  modelID             INT UNSIGNED NOT NULL AUTO_INCREMENT,
  subID               INT UNSIGNED NOT NULL,
  dsID                INT UNSIGNED NOT NULL,
  modelAlgorithm      CHAR(1)      NOT NULL
    COMMENT 'X = XGBoost (serves predictions), R = Random Forest (baseline on masked data, evaluation only)',
  modelVersion        INT UNSIGNED NOT NULL,
  modelIsActive       BOOLEAN      NOT NULL DEFAULT FALSE
    COMMENT '1 = serving predictions; only XGBoost (X) can be active, one per subject',
  modelActiveKey      TINYINT GENERATED ALWAYS AS (IF(modelIsActive, 1, NULL)) STORED
    COMMENT 'Helper: 1 when active, else NULL; makes the unique key allow one active model',
  modelArtifactPath   VARCHAR(255) NOT NULL,
  modelArtifactSha256 CHAR(64)     NOT NULL,
  modelRandomSeed     INT          NULL,
  modelParams         JSON         NULL
    COMMENT 'Settings the model was trained with (ml/params.py); NULL for versions before auto-tune',
  modelTrainedAt      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (modelID),
  UNIQUE KEY uq_model_version (subID, modelAlgorithm, modelVersion),
  UNIQUE KEY uq_model_one_active (subID, modelAlgorithm, modelActiveKey),
  CONSTRAINT ck_model_algorithm CHECK (modelAlgorithm IN ('X', 'R')),
  CONSTRAINT ck_model_serving CHECK (modelAlgorithm = 'X' OR modelIsActive = FALSE),
  CONSTRAINT fk_model_subject FOREIGN KEY (subID) REFERENCES subject (subID),
  CONSTRAINT fk_model_dataset FOREIGN KEY (dsID, subID) REFERENCES dataset (dsID, subID)
) ENGINE=InnoDB;

-- One row per (model, checkpoint, metric), e.g. (7, 2, 'accuracy').
CREATE TABLE model_evaluation (
  modelID        INT UNSIGNED     NOT NULL,
  evalCheckpoint TINYINT UNSIGNED NOT NULL,
  evalMetric     VARCHAR(30)      NOT NULL,
  evalValue      DECIMAL(8,6)     NOT NULL,
  evalNRows      INT UNSIGNED     NOT NULL,
  PRIMARY KEY (modelID, evalCheckpoint, evalMetric),
  CONSTRAINT ck_eval_checkpoint CHECK (evalCheckpoint BETWEEN 1 AND 5),
  CONSTRAINT fk_eval_model
    FOREIGN KEY (modelID) REFERENCES ml_model (modelID) ON DELETE CASCADE
) ENGINE=InnoDB;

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

-- ---------------------------------------------------------------------
-- PREDICTION: history kept. predCheckpoint is the carry-mark slot that
-- triggered it. Per (enrollment, checkpoint) at most one row is current;
-- the application sets older rows to predIsCurrent = 0 in the same
-- transaction as the insert. predShap should hold feature names, the
-- base value and the class index so the explanation is reproducible.
-- ---------------------------------------------------------------------
CREATE TABLE prediction (
  predID             BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT,
  userID             INT UNSIGNED     NOT NULL,
  offerID            INT UNSIGNED     NOT NULL,
  modelID            INT UNSIGNED     NOT NULL,
  predCheckpoint     TINYINT UNSIGNED NOT NULL
    COMMENT 'Carry-mark slot (1-5) whose entry triggered this prediction',
  predTier           TINYINT UNSIGNED NOT NULL
    COMMENT '0 = At Risk (0-9), 1 = Monitor (10-14), 2 = On Track (15-20)',
  predShap           JSON             NOT NULL,
  predInputsSnapshot JSON             NOT NULL,
  predIsCurrent      BOOLEAN          NOT NULL DEFAULT TRUE
    COMMENT '1 = latest prediction for this enrollment and checkpoint, 0 = history',
  predCurrentKey     TINYINT GENERATED ALWAYS AS (IF(predIsCurrent, 1, NULL)) STORED
    COMMENT 'Helper: 1 when current, else NULL; makes the unique key allow one current row',
  predCreatedAt      DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (predID),
  UNIQUE KEY uq_pred_one_current (userID, offerID, predCheckpoint, predCurrentKey),
  KEY ix_pred_model (modelID),
  CONSTRAINT ck_pred_checkpoint CHECK (predCheckpoint BETWEEN 1 AND 5),
  CONSTRAINT ck_pred_tier CHECK (predTier IN (0, 1, 2)),
  CONSTRAINT fk_pred_enrollment FOREIGN KEY (userID, offerID)
    REFERENCES enrollment (userID, offerID) ON DELETE CASCADE,
  CONSTRAINT fk_pred_model FOREIGN KEY (modelID) REFERENCES ml_model (modelID)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------
-- INTEGRITY CHECK VIEWS (both should return zero rows)
-- Plain FKs cannot enforce these cross-table rules; the application
-- enforces them and these views prove it in tests.
-- ---------------------------------------------------------------------
CREATE VIEW v_check_prediction_model_subject AS
SELECT p.predID, p.userID, p.offerID, p.modelID,
       so.subID AS enrollmentSubID, m.subID AS modelSubID
  FROM prediction p
  JOIN subject_offering so ON so.offerID = p.offerID
  JOIN ml_model m          ON m.modelID  = p.modelID
 WHERE so.subID <> m.subID;

CREATE VIEW v_check_harvest_subject AS
SELECT e.userID, e.offerID, e.harvestedDsID,
       so.subID AS enrollmentSubID, d.subID AS datasetSubID
  FROM enrollment e
  JOIN subject_offering so ON so.offerID = e.offerID
  JOIN dataset d           ON d.dsID     = e.harvestedDsID
 WHERE so.subID <> d.subID;

-- DATA DICTIONARY: lists every column that carries a comment (codes etc.)
--   SELECT TABLE_NAME, COLUMN_NAME, COLUMN_COMMENT
--     FROM information_schema.COLUMNS
--    WHERE TABLE_SCHEMA = 'emse' AND COLUMN_COMMENT <> ''
--    ORDER BY TABLE_NAME, ORDINAL_POSITION;

-- Dashboard / harvest: enrollments ready to harvest for one subject
-- (replace :subID). "Complete" = has a final mark and not yet harvested.
--   SELECT e.*
--     FROM enrollment e
--     JOIN subject_offering so ON so.offerID = e.offerID
--    WHERE so.subID = :subID
--      AND e.enrFinalMark IS NOT NULL
--      AND e.harvestedDsID IS NULL;

-- ---------------------------------------------------------------------
-- TRIGGERS (run with the mysql client; DELIMITER is a client command)
-- ---------------------------------------------------------------------
DELIMITER $$

-- Lock subNumSlots once carry marks or a model exist for the subject.
CREATE TRIGGER trg_subject_slots_lock
BEFORE UPDATE ON subject
FOR EACH ROW
BEGIN
  IF NEW.subNumSlots <> OLD.subNumSlots THEN
    IF EXISTS (SELECT 1 FROM ml_model WHERE subID = OLD.subID)
       OR EXISTS (SELECT 1
                    FROM carry_mark cm
                    JOIN subject_offering so ON so.offerID = cm.offerID
                   WHERE so.subID = OLD.subID) THEN
      SIGNAL SQLSTATE '45000'
        SET MESSAGE_TEXT = 'subNumSlots is locked: carry marks or a model already exist for this subject';
    END IF;
  END IF;
END$$

-- An enrollment can only be harvested if it has a final mark.
-- (A CHECK cannot do this: MySQL forbids CHECK on a column that has a
-- referential action, and harvestedDsID uses ON DELETE SET NULL.)
CREATE TRIGGER trg_enrollment_harvest_needs_final
BEFORE UPDATE ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.harvestedDsID IS NOT NULL AND NEW.enrFinalMark IS NULL THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'cannot harvest an enrollment without a final mark';
  END IF;
END$$

-- A dataset's records are frozen while any ml_model row points at it (dsID).
-- To delete a dataset, the application first removes its unapplied trial models.
CREATE TRIGGER trg_dataset_record_frozen_bi
BEFORE INSERT ON dataset_record
FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM ml_model WHERE dsID = NEW.dsID) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'dataset is frozen: a model was trained on it';
  END IF;
END$$

CREATE TRIGGER trg_dataset_record_frozen_bu
BEFORE UPDATE ON dataset_record
FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM ml_model WHERE dsID = OLD.dsID) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'dataset is frozen: a model was trained on it';
  END IF;
END$$

CREATE TRIGGER trg_dataset_record_frozen_bd
BEFORE DELETE ON dataset_record
FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM ml_model WHERE dsID = OLD.dsID) THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'dataset is frozen: a model was trained on it';
  END IF;
END$$

-- A carry mark must fit its slot: slot within the subject's subNumSlots,
-- and mark within the slot maximum (no subject_slot row = 20).
CREATE TRIGGER trg_carry_mark_max_bi
BEFORE INSERT ON carry_mark
FOR EACH ROW
BEGIN
  DECLARE vMax DECIMAL(5,2);
  DECLARE vSlots TINYINT UNSIGNED;
  SELECT s.subNumSlots, COALESCE(ss.slotMax, 20.00) INTO vSlots, vMax
    FROM subject_offering so
    JOIN subject s            ON s.subID = so.subID
    LEFT JOIN subject_slot ss ON ss.subID = so.subID AND ss.cmSlot = NEW.cmSlot
   WHERE so.offerID = NEW.offerID;
  IF NEW.cmSlot > vSlots THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'carry-mark slot is beyond the subject''s number of slots';
  END IF;
  IF NEW.cmMark > vMax THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'carry mark is above the slot maximum';
  END IF;
END$$

CREATE TRIGGER trg_carry_mark_max_bu
BEFORE UPDATE ON carry_mark
FOR EACH ROW
BEGIN
  DECLARE vMax DECIMAL(5,2);
  DECLARE vSlots TINYINT UNSIGNED;
  SELECT s.subNumSlots, COALESCE(ss.slotMax, 20.00) INTO vSlots, vMax
    FROM subject_offering so
    JOIN subject s            ON s.subID = so.subID
    LEFT JOIN subject_slot ss ON ss.subID = so.subID AND ss.cmSlot = NEW.cmSlot
   WHERE so.offerID = NEW.offerID;
  IF NEW.cmSlot > vSlots THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'carry-mark slot is beyond the subject''s number of slots';
  END IF;
  IF NEW.cmMark > vMax THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'carry mark is above the slot maximum';
  END IF;
END$$

-- Slot maximum: slot must exist for the subject, and the effective maximum
-- (row value, or 20 when there is no row) cannot change once any carry
-- mark exists in that slot of the subject.
CREATE TRIGGER trg_subject_slot_bi
BEFORE INSERT ON subject_slot
FOR EACH ROW
BEGIN
  IF NEW.cmSlot > (SELECT subNumSlots FROM subject WHERE subID = NEW.subID) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'slot is beyond the subject''s number of slots';
  END IF;
  IF NEW.slotMax <> 20.00 AND EXISTS (
       SELECT 1 FROM carry_mark cm JOIN subject_offering so ON so.offerID = cm.offerID
        WHERE so.subID = NEW.subID AND cm.cmSlot = NEW.cmSlot) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'slot maximum is locked: carry marks already exist in this slot';
  END IF;
END$$

CREATE TRIGGER trg_subject_slot_bu
BEFORE UPDATE ON subject_slot
FOR EACH ROW
BEGIN
  IF NEW.subID <> OLD.subID OR NEW.cmSlot <> OLD.cmSlot THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'subject_slot keys cannot change';
  END IF;
  IF NEW.slotMax <> OLD.slotMax AND EXISTS (
       SELECT 1 FROM carry_mark cm JOIN subject_offering so ON so.offerID = cm.offerID
        WHERE so.subID = OLD.subID AND cm.cmSlot = OLD.cmSlot) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'slot maximum is locked: carry marks already exist in this slot';
  END IF;
END$$

CREATE TRIGGER trg_subject_slot_bd
BEFORE DELETE ON subject_slot
FOR EACH ROW
BEGIN
  IF OLD.slotMax <> 20.00 AND EXISTS (
       SELECT 1 FROM carry_mark cm JOIN subject_offering so ON so.offerID = cm.offerID
        WHERE so.subID = OLD.subID AND cm.cmSlot = OLD.cmSlot) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'slot maximum is locked: carry marks already exist in this slot';
  END IF;
END$$

-- Final mark: at most the subject's maximum (subFinalMax).
CREATE TRIGGER trg_enrollment_final_max_bi
BEFORE INSERT ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.enrFinalMark IS NOT NULL AND NEW.enrFinalMark > (
       SELECT s.subFinalMax FROM subject_offering so JOIN subject s ON s.subID = so.subID
        WHERE so.offerID = NEW.offerID) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark is above the subject''s final mark maximum';
  END IF;
END$$

CREATE TRIGGER trg_enrollment_final_max_bu
BEFORE UPDATE ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.enrFinalMark IS NOT NULL AND NEW.enrFinalMark > (
       SELECT s.subFinalMax FROM subject_offering so JOIN subject s ON s.subID = so.subID
        WHERE so.offerID = NEW.offerID) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark is above the subject''s final mark maximum';
  END IF;
END$$

-- The final mark maximum cannot change once any final mark exists for the
-- subject (a new maximum would reinterpret the marks already entered).
-- Dataset uploads do not lock it: training data is stored on 0-20.
CREATE TRIGGER trg_subject_final_max_lock
BEFORE UPDATE ON subject
FOR EACH ROW
BEGIN
  IF NEW.subFinalMax <> OLD.subFinalMax AND EXISTS (
       SELECT 1 FROM enrollment e JOIN subject_offering so ON so.offerID = e.offerID
        WHERE so.subID = OLD.subID AND e.enrFinalMark IS NOT NULL) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'final mark maximum is locked: final marks have been entered';
  END IF;
END$$

DELIMITER ;