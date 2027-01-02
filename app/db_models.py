# Database tables as Python classes (mirrors database/schema.sql).
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# BIGINT keys on MySQL, plain integers on SQLite
BigIntPK = db.BigInteger().with_variant(db.Integer, "sqlite")

ROLE_LABELS = {"S": "student", "L": "lecturer", "A": "admin"}


class User(db.Model):
    # Login account of a student, lecturer or admin.
    __tablename__ = "user"
    userID = db.Column(db.Integer, primary_key=True)
    userEmail = db.Column(db.String(254), nullable=False, unique=True)
    userFullName = db.Column(db.String(100), nullable=False)
    userPasswordHash = db.Column(db.String(255), nullable=False)
    userMustChangePassword = db.Column(db.Boolean, nullable=False, default=True)
    userRole = db.Column(db.CHAR(1), nullable=False)
    userIsActive = db.Column(db.Boolean, nullable=False, default=True)

    student = db.relationship("Student", uselist=False, back_populates="user",
                              foreign_keys="Student.userID")
    lecturer = db.relationship("Lecturer", uselist=False, back_populates="user",
                               foreign_keys="Lecturer.userID")


class Student(db.Model):
    # Student number of a student account.
    __tablename__ = "student"
    userID = db.Column(db.Integer, db.ForeignKey("user.userID"), primary_key=True)
    userRole = db.Column(db.CHAR(1), nullable=False, default="S")
    studNo = db.Column(db.String(20), nullable=False, unique=True)
    user = db.relationship("User", back_populates="student", foreign_keys=[userID])


class Lecturer(db.Model):
    # Lecturer number of a lecturer account.
    __tablename__ = "lecturer"
    userID = db.Column(db.Integer, db.ForeignKey("user.userID"), primary_key=True)
    userRole = db.Column(db.CHAR(1), nullable=False, default="L")
    lectNo = db.Column(db.String(20), nullable=False, unique=True)
    user = db.relationship("User", back_populates="lecturer", foreign_keys=[userID])


class AuditLog(db.Model):
    # Who did what, and when.
    __tablename__ = "audit_log"
    logID = db.Column(BigIntPK, primary_key=True)
    userID = db.Column(db.Integer, db.ForeignKey("user.userID"), nullable=False)
    logAction = db.Column(db.String(50), nullable=False)
    logEntityType = db.Column(db.String(30))
    logEntityID = db.Column(db.String(100))
    logDetail = db.Column(db.JSON(none_as_null=True))
    logCreatedAt = db.Column(db.DateTime, server_default=db.func.now())


class Subject(db.Model):
    # A subject and its assessment structure.
    __tablename__ = "subject"
    subID = db.Column(db.Integer, primary_key=True)
    subCode = db.Column(db.String(20), nullable=False, unique=True)
    subName = db.Column(db.String(150), nullable=False)
    subNumSlots = db.Column(db.SmallInteger, nullable=False)
    subAssessType = db.Column(db.CHAR(1), nullable=False, default="E")  # E exam + coursework, C coursework only
    subFinalMax = db.Column(db.Numeric(5, 2), nullable=False, default=100)  # final mark is out of this


class SubjectSlot(db.Model):
    # Maximum score of each carry mark; no row means 20.
    __tablename__ = "subject_slot"
    subID = db.Column(db.Integer, db.ForeignKey("subject.subID"), primary_key=True)
    cmSlot = db.Column(db.SmallInteger, primary_key=True)
    slotMax = db.Column(db.Numeric(5, 2), nullable=False, default=20)


class Dataset(db.Model):
    # A training dataset, uploaded or harvested.
    __tablename__ = "dataset"
    dsID = db.Column(db.Integer, primary_key=True)
    subID = db.Column(db.Integer, db.ForeignKey("subject.subID"), nullable=False)
    uploadedBy = db.Column(db.Integer, db.ForeignKey("user.userID"), nullable=False)
    dsSource = db.Column(db.CHAR(1), nullable=False)
    dsFileName = db.Column(db.String(255))
    dsFileHash = db.Column(db.CHAR(64))
    dsRowCount = db.Column(db.Integer, nullable=False, default=0)
    dsIsRetired = db.Column(db.Boolean, nullable=False, default=False)
    dsCreatedAt = db.Column(db.DateTime, server_default=db.func.now())


class DatasetRecord(db.Model):
    # One past student in a dataset, with no identity.
    __tablename__ = "dataset_record"
    dsID = db.Column(db.Integer, db.ForeignKey("dataset.dsID"), primary_key=True)
    recNo = db.Column(db.Integer, primary_key=True)
    recCm1 = db.Column(db.Numeric(4, 2), nullable=False)
    recCm2 = db.Column(db.Numeric(4, 2))
    recCm3 = db.Column(db.Numeric(4, 2))
    recCm4 = db.Column(db.Numeric(4, 2))
    recCm5 = db.Column(db.Numeric(4, 2))
    recAbsences = db.Column(db.SmallInteger)
    recStudyTime = db.Column(db.SmallInteger)
    recPastFailures = db.Column(db.SmallInteger)
    recActivities = db.Column(db.SmallInteger)
    recFinalMark = db.Column(db.Numeric(4, 2), nullable=False)


class SubjectOffering(db.Model):
    # A class: one subject, semester and group.
    __tablename__ = "subject_offering"
    offerID = db.Column(db.Integer, primary_key=True)
    subID = db.Column(db.Integer, db.ForeignKey("subject.subID"), nullable=False)
    lectUserID = db.Column(db.Integer, db.ForeignKey("lecturer.userID"))  # NULL = not claimed yet
    offerSemester = db.Column(db.String(20), nullable=False)
    offerGroup = db.Column(db.String(20), nullable=False)
    offerClosedAt = db.Column(db.DateTime)  # NULL = open
    subject = db.relationship("Subject")


class Enrollment(db.Model):
    # One student in one class, with their details and final mark.
    __tablename__ = "enrollment"
    userID = db.Column(db.Integer, db.ForeignKey("student.userID"), primary_key=True)
    offerID = db.Column(db.Integer, db.ForeignKey("subject_offering.offerID"), primary_key=True)
    enrAbsences = db.Column(db.SmallInteger)
    enrStudyTime = db.Column(db.SmallInteger)
    enrPastFailures = db.Column(db.SmallInteger)
    enrActivities = db.Column(db.SmallInteger)
    enrFinalMark = db.Column(db.Numeric(5, 2))  # as typed, 0 to subject.subFinalMax
    enrStatus = db.Column(db.CHAR(1), nullable=False, default="O")  # O ongoing, W withdrawn, C complete
    harvestedDsID = db.Column(db.Integer, db.ForeignKey("dataset.dsID"))

    offering = db.relationship("SubjectOffering")
    student = db.relationship("Student")
    carry_marks = db.relationship("CarryMark", order_by="CarryMark.cmSlot",
                                  cascade="all, delete-orphan")

    @property
    def is_complete(self) -> bool:
        # True once the final mark is entered.
        return self.enrFinalMark is not None


class CarryMark(db.Model):
    # One carry mark of one student.
    __tablename__ = "carry_mark"
    __table_args__ = (db.ForeignKeyConstraint(
        ["userID", "offerID"], ["enrollment.userID", "enrollment.offerID"]),)
    userID = db.Column(db.Integer, primary_key=True)
    offerID = db.Column(db.Integer, primary_key=True)
    cmSlot = db.Column(db.SmallInteger, primary_key=True)
    cmMark = db.Column(db.Numeric(5, 2), nullable=False)  # raw, out of the slot max


class MlModel(db.Model):
    # A trained model version and its file.
    __tablename__ = "ml_model"
    modelID = db.Column(db.Integer, primary_key=True)
    subID = db.Column(db.Integer, db.ForeignKey("subject.subID"), nullable=False)
    dsID = db.Column(db.Integer, db.ForeignKey("dataset.dsID"), nullable=False)
    modelAlgorithm = db.Column(db.CHAR(1), nullable=False)  # X = XGBoost, R = Random Forest
    modelVersion = db.Column(db.Integer, nullable=False)
    modelIsActive = db.Column(db.Boolean, nullable=False, default=False)
    modelArtifactPath = db.Column(db.String(255), nullable=False)
    modelArtifactSha256 = db.Column(db.CHAR(64), nullable=False)
    modelRandomSeed = db.Column(db.Integer)
    modelParams = db.Column(db.JSON(none_as_null=True))
    modelTrainedAt = db.Column(db.DateTime, server_default=db.func.now())
    evaluations = db.relationship("ModelEvaluation", cascade="all, delete-orphan")


class ModelEvaluation(db.Model):
    # One score of a model at one checkpoint.
    __tablename__ = "model_evaluation"
    modelID = db.Column(db.Integer, db.ForeignKey("ml_model.modelID"), primary_key=True)
    evalCheckpoint = db.Column(db.SmallInteger, primary_key=True)
    evalMetric = db.Column(db.String(30), primary_key=True)
    evalValue = db.Column(db.Numeric(8, 6), nullable=False)
    evalNRows = db.Column(db.Integer, nullable=False)


class TuningJob(db.Model):
    # One Auto-tune or manual training run.
    __tablename__ = "tuning_job"
    jobID = db.Column(db.Integer, primary_key=True)
    subID = db.Column(db.Integer, db.ForeignKey("subject.subID"), nullable=False)
    jobKind = db.Column(db.CHAR(1), nullable=False)  # A = Auto-tune, M = manual train
    jobState = db.Column(db.String(12), nullable=False)
    jobLevel = db.Column(db.String(10))
    jobProgressDone = db.Column(db.Integer, nullable=False, default=0)
    jobProgressTotal = db.Column(db.Integer, nullable=False, default=0)
    jobSecPerCandidate = db.Column(db.Numeric(8, 3))
    jobPid = db.Column(db.Integer)
    jobProcStart = db.Column(db.BigInteger)
    jobTimeoutSec = db.Column(db.Integer)
    jobDatasetIDs = db.Column(db.JSON, nullable=False)
    xgbModelID = db.Column(db.Integer, db.ForeignKey("ml_model.modelID"))
    rfModelID = db.Column(db.Integer, db.ForeignKey("ml_model.modelID"))
    jobSettings = db.Column(db.JSON(none_as_null=True))
    jobError = db.Column(db.String(255))
    jobNote = db.Column(db.String(255))
    userID = db.Column(db.Integer, db.ForeignKey("user.userID"), nullable=False)
    jobStartedAt = db.Column(db.DateTime, server_default=db.func.now())
    jobEndedAt = db.Column(db.DateTime)


class SystemSetting(db.Model):
    # A saved system setting.
    __tablename__ = "system_setting"
    setKey = db.Column(db.String(50), primary_key=True)
    setValue = db.Column(db.String(255), nullable=False)
    userID = db.Column(db.Integer, db.ForeignKey("user.userID"))
    setUpdatedAt = db.Column(db.DateTime, server_default=db.func.now())


class Prediction(db.Model):
    # One prediction with its SHAP explanation.
    __tablename__ = "prediction"
    __table_args__ = (db.ForeignKeyConstraint(
        ["userID", "offerID"], ["enrollment.userID", "enrollment.offerID"]),)
    predID = db.Column(BigIntPK, primary_key=True)
    userID = db.Column(db.Integer, nullable=False)
    offerID = db.Column(db.Integer, nullable=False)
    modelID = db.Column(db.Integer, db.ForeignKey("ml_model.modelID"), nullable=False)
    predCheckpoint = db.Column(db.SmallInteger, nullable=False)
    predTier = db.Column(db.SmallInteger, nullable=False)
    predShap = db.Column(db.JSON, nullable=False)
    predInputsSnapshot = db.Column(db.JSON, nullable=False)
    predIsCurrent = db.Column(db.Boolean, nullable=False, default=True)
    predCreatedAt = db.Column(db.DateTime, server_default=db.func.now())
