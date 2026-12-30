-- EMSE database schema (MySQL 8.0.16+)

CREATE DATABASE IF NOT EXISTS emse
  DEFAULT CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
USE emse;

-- Users and their student / lecturer details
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

-- Who did what, and when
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

-- Subjects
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

-- Maximum score of each carry mark (no row = 20)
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

-- Training datasets and their de-identified records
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

-- CM1 is required; all marks are on the 0-20 scale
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

-- One class (group) of a subject in a semester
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

-- Students enrolled in a class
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

-- Carry marks as entered, out of the slot maximum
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

-- Trained models; only one active XGBoost model per subject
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

-- One row per model, checkpoint and metric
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

-- Predictions; one current row per student, class and checkpoint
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

-- Checks: both views should return no rows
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

-- Triggers
DELIMITER $$

-- Lock the number of carry marks once marks or a model exist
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

-- Only an enrollment with a final mark can be harvested
CREATE TRIGGER trg_enrollment_harvest_needs_final
BEFORE UPDATE ON enrollment
FOR EACH ROW
BEGIN
  IF NEW.harvestedDsID IS NOT NULL AND NEW.enrFinalMark IS NULL THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'cannot harvest an enrollment without a final mark';
  END IF;
END$$

-- Lock a dataset's records while a model uses it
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

-- A carry mark must fit its slot and maximum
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

-- Lock a slot maximum once marks exist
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

-- Final mark can't exceed the subject's maximum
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

-- Lock the final mark maximum once a final mark exists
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