import httpx

BASE = "http://127.0.0.1:8000"


def login(email: str, password: str) -> str:
    res = httpx.post(f"{BASE}/auth/login", data={"username": email, "password": password})
    return res.json()["access_token"]


student_headers = {"Authorization": f"Bearer {login('aigerim@example.com', 'aigerim-demo-pass')}"}

# 1. REST checks
rest_cases = [
    ("POST /students (anon)", "POST", "/students", {"name": "Hacker", "email": "h@example.com"}, None, 401),
    ("POST /students (student)", "POST", "/students", {"name": "Hacker", "email": "h@example.com"}, student_headers, 403),
    ("GET /enrollments (anon)", "GET", "/enrollments", None, None, 401),
    ("GET /enrollments (student)", "GET", "/enrollments", None, student_headers, 403),
]

failed = 0
for title, method, path, body, headers, expected in rest_cases:
    res = httpx.request(method, BASE + path, json=body, headers=headers)
    ok = res.status_code == expected
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {title:<30} got {res.status_code}, want {expected}")

# 2. GraphQL mutation check (BOLA via GraphQL)
gql_query = 'mutation { enroll(input: {courseId: "web-security", studentId: "2"}) { userErrors { code message } } }'
gql_res = httpx.post(f"{BASE}/graphql", json={"query": gql_query}, headers=student_headers).json()
errors = gql_res.get("data", {}).get("enroll", {}).get("userErrors", [])
gql_ok = bool(errors and errors[0]["code"] == "FORBIDDEN")
failed += not gql_ok
print(f"{'ok  ' if gql_ok else 'FAIL'} {'GraphQL enroll other (student)':<30} {errors}")

print(f"{len(rest_cases) + 1 - failed} of {len(rest_cases) + 1} as expected")