VERSION = "2.0-structured-demo"
NOTICE_VERSION = "demo-en-1"
ASSENT_VERSION = "demo-en-1"

RATING_OPTIONS = (
    (1, "Strongly disagree"),
    (2, "Disagree"),
    (3, "Neither agree nor disagree"),
    (4, "Agree"),
    (5, "Strongly agree"),
    ("not_applicable", "Not applicable"),
    ("not_sure", "Not sure"),
    ("prefer_not_to_answer", "Prefer not to answer"),
)

RATING_PROMPTS = (
    "Teachers explain lessons in a way I can understand.",
    "I feel comfortable asking questions when I do not understand.",
    "I have access to the learning materials I need.",
    "I receive helpful feedback about my schoolwork.",
    "The amount of schoolwork I am expected to do is manageable.",
    "I feel safe during the school day.",
    "Students are generally treated with respect.",
    "I know which adult at school I can approach when I need help.",
    "Adults at school take students' concerns seriously.",
    "The school responds appropriately to bullying or harassment.",
    "The toilets I use at school are clean.",
    "I can get clean drinking water when I need it at school.",
    "When school meals are provided, there is enough food for me.",
    "I have a suitable space at school to study.",
    "I can use the practical equipment I need for my subjects.",
    "Students have meaningful opportunities to suggest improvements.",
)

PRIORITY_OPTIONS = (
    ("teaching_and_learning", "Teaching and learning"),
    ("learning_materials", "Learning materials"),
    ("workload", "Workload"),
    ("safety_and_bullying", "Safety and bullying"),
    ("counselling_and_support", "Counselling and support"),
    ("meals", "Meals"),
    ("drinking_water", "Drinking water"),
    ("toilets_and_cleanliness", "Toilets and cleanliness"),
    ("classrooms_and_study_spaces", "Classrooms and study spaces"),
    ("fairness_and_discipline", "Fairness and discipline"),
    ("student_participation", "Student participation"),
    ("school_fees_and_financial_pressure", "School fees and financial pressure"),
    ("other", "Other"),
    ("none", "None"),
    ("not_sure", "Not sure"),
)

REGISTRY = {
    "reference_period": "Think about this school term.",
    "rating_options": RATING_OPTIONS,
    "questions": [
        {"id": f"Q{number:02}", "kind": "rating", "prompt": prompt}
        for number, prompt in enumerate(RATING_PROMPTS, 1)
    ] + [
        {
            "id": "Q17",
            "kind": "priorities",
            "prompt": "Which areas most need improvement this term? Choose up to three.",
            "options": PRIORITY_OPTIONS,
            "maximum": 3,
            "exclusive": ["none", "not_sure"],
        }
    ],
    "disabled_questions": ["Q18", "Q19"],
    "notice": (
        "This local demo uses a fictitious school. Use made-up answers. "
        "Taking part is your choice. You can skip any question or stop before submitting. "
        "Comments are disabled. The demo saves your selected answers on this computer. "
        "Closing the page discards any answers you have yet to send."
    ),
    "assent": "I have read or had the information explained to me, and I choose to take part.",
}
