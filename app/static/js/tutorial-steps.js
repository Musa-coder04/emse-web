/* Tutorial steps for each role, in sidebar order.
   el: what to point at; filled: must exist, or the example picture is shown; title and text: the explanation */
const TUTORIAL = {
  admin: [
    { view: 'dashboard', label: 'Dashboard', steps: [
      { el: '#view-dashboard .grid-4', title: 'User counts', text: 'How many accounts EMSE has in total, and how many are lecturers and students.' },
      { el: '#view-dashboard .card:has(#rcA)', title: 'Role Assignment', text: 'What each role can do and how many people have it. The button on the right lists the people in that role.' },
    ] },
    { view: 'users', label: 'Users & Roles', steps: [
      { el: '#view-users .topbar .btn', title: 'Import Accounts (CSV)', text: 'Creates many accounts at once from a CSV file. You see a preview first, and nothing is created until you confirm.' },
      { el: '#usersSearch, #usersRole, #usersStatus', title: 'Search and filters', text: 'Find a person by name, email or ID number, or show one role or status only.' },
      { el: '.table-wrap:has(#usersBody)', filled: '#usersBody td + td', title: 'Accounts', text: 'Every account. Change role fixes a wrong role. Disable blocks the login but keeps the records, and Reactivate undoes it. Click a column heading to sort.' },
    ] },
    { view: 'subjects', label: 'Subjects', steps: [
      { el: '#view-subjects > .topbar .btn', title: '+ New Subject', text: 'Adds a subject: its code, name, number of carry marks and maximum marks.' },
      { el: '.table-wrap:has(#subjectsBody)', filled: '#subjectsBody td + td', title: 'Subjects', text: 'Each subject with its carry-mark maximums, and how many classes, datasets and models it has.' },
      { el: '#view-subjects .card-header .btn', title: '+ New Offering', text: 'Opens a class: one group of a subject in one semester. Leave the lecturer empty to let a lecturer claim it.' },
      { el: '.table-wrap:has(#offeringsBody)', filled: '#offeringsBody td + td', title: 'Offerings', text: 'Every class, who teaches it, how many students it has and whether it is open. You can edit, close, reopen or delete a class here.' },
    ] },
    { view: 'model', label: 'Model Configuration', steps: [
      { el: '#modelSubject', filled: '#modelSubject option', title: 'Subject', text: 'Each subject has its own model. Choose which one to look at; everything below follows it.' },
      { el: '#retrainBtn', title: 'Retrain Model', text: 'Trains a new model from the current datasets with the settings already in use, and starts using it.' },
      { el: '#autoTuneBtn', title: 'Auto-tune', text: 'Tries many settings and offers the best one. Choose Quick, Standard or Thorough when it asks. Nothing changes until you click Apply Model.' },
      { el: '.split-row', title: 'Train/test split', text: 'How past students are divided: 80/20 means the model learns from 80% and is tested on the other 20%. Keep 80/20 if you are not sure.' },
      { el: '#tunePanel', filled: '#tunePanel .tune-toggle', title: 'Tuning values', text: 'Opens the values that control how the model learns. You can change them and train by hand. Auto-tune is easier.' },
      { el: '.card:has(#slotsBody)', filled: '#slotsBody td + td', title: 'Maximum marks', text: 'What each carry mark and the final mark are out of. A maximum is locked once marks have been entered.' },
      { el: '.card:has(#xgbBody)', filled: '#xgbBody td + td', title: 'XGBoost scores', text: 'How well the model predicts after each carry mark. This is the model that makes the predictions. Higher is better.' },
      { el: '.card:has(#rfBody)', filled: '#rfBody td + td', title: 'Random Forest scores', text: 'A second model, used only for comparison. It never makes the predictions people see.' },
    ] },
    { view: 'datasets', label: 'Dataset Management', steps: [
      { el: '#view-datasets .head-actions .btn:not(.btn-primary)', title: 'Harvest Completed', text: 'Turns finished classes into training data, without names, student numbers or emails.' },
      { el: '#view-datasets .head-actions .btn-primary', title: '+ Upload Dataset', text: 'Adds past results from a CSV file. Files with names, numbers or emails are refused.' },
      { el: '.table-wrap:has(#datasetsBody)', filled: '#datasetsBody td + td', title: 'Datasets', text: 'The data the models learn from. Retire leaves a dataset out of future training, and you can restore it later.' },
    ] },
    { view: 'settings', label: 'System Settings', steps: [
      { el: '#backupRow', title: 'Daily backup', text: 'The time when the database and trained models are saved each day, and when that last happened. Click the time to choose another on a clock.' },
      { el: '#workersRow', title: 'Password hashing workers', text: 'How many passwords are secured at once during an import. Automatic suits most computers.' },
      { el: '#hideRow', title: 'Hide disabled accounts', text: 'Keeps Users & Roles shorter by leaving out disabled accounts. Nothing is deleted.' },
      { el: '#versionsRow', title: 'Software versions', text: 'The versions behind the models, for reference when you report a problem.' },
    ] },
    { view: 'profile', label: 'Profile', steps: [
      { el: '#profileMount', filled: '#profileMount .card', title: 'Your profile', text: 'Change your name or password here. Show Tutorial, at the top right, brings you back to this tutorial.' },
    ] },
  ],

  lecturer: [
    { view: 'dashboard', label: 'Dashboard', steps: [
      { el: '#perfCard', filled: '.class-pick-card', title: 'Student Performance Overview', text: 'How many students are At Risk, Monitor and On Track in each class. The buttons change the chart style.' },
      { el: '.card:has(#catList)', filled: '.class-pick-card', title: 'Students by category', text: 'The same counts across all your classes, so you can see who needs attention first.' },
    ] },
    { view: 'myclasses', label: 'My Classes', steps: [
      { el: '#classPicker', filled: '.class-pick-card', title: 'Your classes', text: 'Choose a class to see its students below.' },
      { el: '#classSearch, #classPred, #classStatus', filled: '.class-pick-card', title: 'Search and filters', text: 'Find a student by name or number, or show one prediction or status only.' },
      { el: '.inline-field:has(#totalSessions)', filled: '.class-pick-card', title: 'Total sessions', text: 'How many times the class meets in the semester. It is used to work out attendance from absences.' },
      { el: '#predictBtn', filled: '.class-pick-card', title: 'Run Prediction', text: 'Predicts every student in the class from the marks entered so far. Run it again after adding marks, because predictions do not update by themselves.' },
      { el: '#classCard', filled: '#classTableBody td + td', title: 'Students', text: 'Marks, details and predicted tier for each student. Edit a student here, or open a prediction to see the reasons behind it.' },
      { el: '#closeBtn, #removeAllBtn, #releaseBtn', filled: '.class-pick-card', title: 'Close, empty or release', text: 'Close a class once every student has a final mark. Remove all students appears only while nobody in the class has marks. Release gives an empty class back so another lecturer can claim it.' },
      { el: '.card:has(#availableBody)', filled: '#availableBody td + td', title: 'Available classes', text: 'Classes with no lecturer yet. Claim the ones you teach.' },
    ] },
    { view: 'upload', label: 'Upload CSV', steps: [
      { el: '.field:has(#uploadClass)', filled: '#uploadClass option', title: 'Target class', text: 'Choose the class before you choose the file.' },
      { el: '#csvExamples', filled: '#csvExamples .csv-example', title: 'Example files', text: 'Two kinds of file: a class list that adds students, then marks for students already in the class. Download a template to start from.' },
      { el: '#dropzone', title: 'Drop your file here', text: 'Drop a CSV file, or click to choose one. It is checked and previewed first, and nothing is saved until you confirm.' },
      { el: '.card:has(#uploadHistoryBody)', filled: '#uploadHistoryBody td + td', title: 'Recent uploads', text: 'Your past uploads, and how many rows were accepted or rejected.' },
    ] },
    { view: 'marks', label: 'Carry Marks', steps: [
      { el: '#marksClass', filled: '#marksClass option', title: 'Class', text: 'Choose the class you want to enter marks for.' },
      { el: '.table-wrap:has(#marksBody)', filled: '#marksBody td + td', title: 'Marks', text: 'Type marks straight into the table. Fill them in order: CM1 before CM2, and so on. Each heading shows the maximum.' },
      { el: '#saveMarks', title: 'Save changes', text: 'Marks you type are not saved until you click this.' },
    ] },
    { view: 'reports', label: 'Reports', steps: [
      { el: '#reportCards', filled: '#reportCards > *', title: 'Class reports', text: 'Export a class as a PDF to print or share.' },
      { el: '#factorTiles', filled: '#factorTiles > *', title: 'Common factors', text: 'How many students each factor is holding back or helping. Click a number to list those students.' },
      { el: '.table-wrap:has(#strBody)', filled: '#strBody td + td', title: 'Strengths and gaps', text: 'What each student needs to strengthen and what they are strong in, from their latest prediction.' },
    ] },
    { view: 'profile', label: 'Profile', steps: [
      { el: '#profileMount', filled: '#profileMount .card', title: 'Your profile', text: 'Change your name or password here. Show Tutorial, at the top right, brings you back to this tutorial.' },
    ] },
  ],

  student: [
    { view: 'dashboard', label: 'Dashboard', steps: [
      { el: '.card:has(#myPerfChart)', filled: '#subjectsBody td + td', title: 'My Performance Overview', text: 'How many of your subjects are At Risk, Monitor and On Track. Stats shows one subject in detail.' },
      { el: '.card:has(#catList)', filled: '#subjectsBody td + td', title: 'Subjects by category', text: 'Which subjects are in each category. Start with the ones at the top.' },
    ] },
    { view: 'subjects', label: 'My Subjects', steps: [
      { el: '.card:has(#subjectsBody)', filled: '#subjectsBody td + td', title: 'Your subjects', text: 'Your absences, study time and predicted category in each subject.' },
    ] },
    { view: 'marks', label: 'Carry Marks', steps: [
      { el: '.card:has(#marksBody)', filled: '#marksBody td + td', title: 'Your carry marks', text: 'The marks your lecturer has entered so far, and what each one is out of. A dash means it is not entered yet.' },
    ] },
    { view: 'results', label: 'My Results', steps: [
      { el: '#shapSubject', filled: '#shapSubject option', title: 'Subject', text: 'Choose a subject. Everything below is about that subject.' },
      { el: '#resHero', filled: '#whyDown li', title: 'Your predicted category', text: 'Where you are heading now, and the next category to aim for. It is an early warning, not your final grade.' },
      { el: '.res-why', filled: '#whyDown li', title: 'Why you got this prediction', text: 'What is holding you back and what is helping you. Strong means a big effect, and slight means a small one.' },
      { el: '.res-todo-box', filled: '#todoList li', title: 'What to do next', text: 'Steps to reach the next category, such as the score you need in your remaining carry marks.' },
      { el: '#shapCard', filled: '#whyDown li', title: 'The same reasons as a chart', text: 'Red bars hold you back and green bars help you. A longer bar has a bigger effect.' },
    ] },
    { view: 'profile', label: 'Profile', steps: [
      { el: '#profileMount', filled: '#profileMount .card', title: 'Your profile', text: 'Change your name or password here. Show Tutorial, at the top right, brings you back to this tutorial.' },
    ] },
  ],
};
