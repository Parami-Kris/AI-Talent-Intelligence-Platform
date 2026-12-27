"""Hand-labeled data for benchmarks/run_embedding_eval.py.

Two questions, deliberately kept apart because the answers differ:

1. SKILL_PAIRS - can embedding similarity of bare skill *names* tell true
   synonyms ("k8s" / "Kubernetes") from look-alikes ("Java" / "JavaScript")?
   If yes, it could back semantic skill matching in pipeline/matcher.py.

2. JOB_RANKING_CASES - does similarity between a whole resume and whole job
   descriptions order good fits above partial fits above poor fits? If yes,
   it can pre-rank the job-match pool before LLM scoring.
"""

SYNONYM_PAIRS = [
    ("Postgres", "PostgreSQL"),
    ("k8s", "Kubernetes"),
    ("REST APIs", "RESTful API design"),
    ("ML", "Machine Learning"),
    ("JS", "JavaScript"),
    ("GCP", "Google Cloud Platform"),
    ("CI/CD", "Continuous Integration"),
    ("NLP", "Natural Language Processing"),
    ("Amazon Web Services", "AWS"),
    ("Node", "Node.js"),
    ("TS", "TypeScript"),
    ("scikit-learn", "sklearn"),
    ("Large Language Models", "LLMs"),
    ("Deep Learning", "Neural Networks"),
    ("Data Visualization", "Data Viz"),
    ("unit testing", "pytest-based testing"),
    ("Version control", "Git"),
    ("Containerization", "Docker"),
    ("Agile", "Scrum"),
    ("SQL", "Structured Query Language"),
]

# Different skills that a naive matcher would plausibly confuse - a false
# match on any of these would wrongly satisfy a JD's must-have.
LOOKALIKE_PAIRS = [
    ("Java", "JavaScript"),
    ("React", "React Native"),
    ("AWS", "Azure"),
    ("C", "C++"),
    ("C#", "C++"),
    ("SQL", "NoSQL"),
    ("Python", "PyTorch"),
    ("Docker", "Kubernetes"),
    ("TensorFlow", "PyTorch"),
    ("MySQL", "PostgreSQL"),
    ("Angular", "AngularJS"),
    ("Go", "Rust"),
    ("Excel", "Power BI"),
    ("Frontend", "Backend"),
    ("iOS", "Android"),
    ("Spark", "Hadoop"),
    ("Kafka", "RabbitMQ"),
    ("Django", "Flask"),
    ("Machine Learning", "Data Engineering"),
    ("Statistics", "Machine Learning"),
]

GOOD, PARTIAL, POOR = 2, 1, 0

JOB_RANKING_CASES = [
    {
        "name": "python_backend_resume",
        "resume": {
            "normalized_skills": ["Python", "Flask", "FastAPI", "MySQL", "PostgreSQL", "REST APIs", "AWS Lambda", "Docker", "pandas"],
            "experience": [
                {
                    "job_title": "Software Engineer",
                    "company": "Acme",
                    "description": "Built REST APIs with Flask deployed on AWS Lambda; optimised MySQL reporting queries; added Docker-based CI.",
                },
                {"job_title": "Intern", "company": "Beta", "description": "Data cleaning scripts in pandas."},
            ],
            "projects": [{"name": "Job tracker", "description": "FastAPI backend and React frontend", "technologies": ["FastAPI", "React"]}],
        },
        "jobs": [
            (GOOD, "Backend Python Engineer", "We are hiring a Backend Engineer to design and build Python services. You will develop REST APIs using FastAPI or Flask, model data in PostgreSQL, and deploy containerised services to AWS. 2+ years Python, SQL, Docker required. Nice to have: Lambda, CI/CD."),
            (GOOD, "API Developer (Django)", "Join our platform team building REST APIs in Python with Django REST Framework. You'll own database design in MySQL, write tests, and ship to AWS. Experience with Docker and SQL query optimisation is a plus."),
            (PARTIAL, "Data Engineer", "Build ETL pipelines with Python, Airflow and Spark. Strong SQL and experience with data warehouses (Snowflake/BigQuery). pandas and AWS experience helpful. You will model data for analytics teams."),
            (PARTIAL, "Full-stack Engineer (React/Node)", "Full-stack role: React frontend and Node.js/Express backend, MongoDB, TypeScript. Some Python scripting is a bonus. You'll build user-facing features end to end."),
            (POOR, "Senior Java Engineer", "Senior Java engineer for our trading platform. Deep experience with Java 17, Spring Boot, Kafka, low-latency systems, and JVM tuning required. 7+ years experience."),
            (POOR, "iOS Developer", "Build our iOS app in Swift and SwiftUI. Experience with Core Data, App Store releases, and mobile UX. Objective-C knowledge is a plus."),
            (POOR, "Registered Nurse", "Registered nurse for our acute care ward. Valid nursing licence required, BLS certification, patient assessment and medication administration. Shift work."),
            (POOR, "Marketing Analyst", "Marketing analyst to own campaign reporting. Excel, Google Analytics, and some SQL. You'll present insights to stakeholders and manage the marketing dashboard."),
        ],
    },
    {
        "name": "ml_engineer_resume",
        "resume": {
            "normalized_skills": ["Python", "PyTorch", "scikit-learn", "LangGraph", "NLP", "SQL", "Docker"],
            "experience": [
                {
                    "job_title": "Machine Learning Engineer",
                    "company": "Gamma",
                    "description": "Trained and deployed PyTorch NLP models for document classification; built LLM agent workflows with LangGraph; served models behind FastAPI in Docker.",
                }
            ],
            "projects": [{"name": "Resume ranker", "description": "LLM-based resume screening with evidence-backed scores", "technologies": ["Python", "LangGraph"]}],
        },
        "jobs": [
            (GOOD, "NLP Engineer", "Build and ship NLP models: text classification, entity extraction and retrieval. Python, PyTorch or TensorFlow, and experience deploying models to production required. LLM experience is a strong plus."),
            (GOOD, "Applied AI Engineer (LLMs)", "Design LLM-powered agents and evaluation pipelines. Python, prompt engineering, LangChain/LangGraph or similar orchestration, and model serving experience. You'll own features from prototype to production."),
            (PARTIAL, "Data Scientist", "Analyse product data, run A/B tests and build predictive models in Python (pandas, scikit-learn). Strong statistics and SQL; communicating insights to stakeholders."),
            (PARTIAL, "Backend Engineer", "Python backend engineer building REST services with FastAPI, PostgreSQL and Docker. Some exposure to ML-serving infrastructure is a plus."),
            (POOR, "Frontend Developer", "Build responsive web UIs with React, TypeScript and CSS. Experience with design systems, accessibility and browser performance."),
            (POOR, "Accountant", "Qualified accountant for month-end close, reconciliations, VAT returns and statutory accounts. ACCA/ACA required. Advanced Excel."),
            (POOR, "Network Engineer", "Configure and maintain Cisco routers and switches, firewalls, VPNs and BGP/OSPF routing. CCNA/CCNP certification preferred."),
        ],
    },
]
