"""Smoke test: parse + render multiple Mermaid diagrams to PNGs."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from renderers.mermaid import parse, render_to_png
from renderers.mermaid.ir import Palette


SAMPLES = {
    "flowchart_lr.png": """
flowchart LR
    A[User Request] --> B{Authenticated?}
    B -->|yes| C[Process Request]
    B -->|no| D[Reject 401]
    C --> E[(Database)]
    C --> F[/Audit Log/]
    E --> G([Response])
    F --> G
""",
    "flowchart_td.png": """
flowchart TD
    Start((Start)) --> Plan[Plan Sprint]
    Plan --> Build[Build]
    Build --> Test{Tests Pass?}
    Test -->|yes| Deploy[[Deploy]]
    Test -->|no| Fix[Fix Bugs]
    Fix --> Build
    Deploy --> End(((Done)))
""",
    "sequence.png": """
sequenceDiagram
    participant U as User
    participant API as API Gateway
    participant S as Service
    participant DB as Database
    U->>API: POST /login
    API->>S: validate(credentials)
    S->>DB: SELECT user
    DB-->>S: row
    S-->>API: token
    API-->>U: 200 OK + token
    U->>API: GET /profile
    API->>S: fetch(token)
    S-->>API: profile
    API-->>U: 200 OK + profile
""",
    "class.png": """
classDiagram
    class Animal {
        +String name
        +int age
        +makeSound() void
    }
    class Dog {
        +String breed
        +bark() void
    }
    class Cat {
        +bool indoor
        +purr() void
    }
    Animal <|-- Dog
    Animal <|-- Cat
    Dog --> Owner : belongs to
    class Owner {
        +String name
    }
""",
    "state.png": """
stateDiagram-v2
    [*] --> Idle
    Idle --> Loading : start
    Loading --> Ready : success
    Loading --> Error : failure
    Ready --> Idle : reset
    Error --> Idle : retry
    Ready --> [*] : done
""",
    "er.png": """
erDiagram
    CUSTOMER {
        int id
        string name
        string email
    }
    ORDER {
        int id
        date placed_at
        decimal total
    }
    LINE_ITEM {
        int id
        int quantity
    }
    PRODUCT {
        int id
        string name
        decimal price
    }
    CUSTOMER ||--o{ ORDER : places
    ORDER ||--|{ LINE_ITEM : contains
    PRODUCT ||--o{ LINE_ITEM : appears_in
""",
    "pie.png": """
pie title Browser Market Share
    "Chrome" : 64.7
    "Safari" : 19.0
    "Edge" : 5.6
    "Firefox" : 3.2
    "Other" : 7.5
""",
    "journey.png": """
journey
    title User Onboarding Journey
    section Discover
      Read Blog Post : 4 : User
      Visit Landing  : 5 : User
    section Sign Up
      Create Account : 3 : User, System
      Verify Email   : 2 : User
    section Use
      First Login    : 4 : User
      Complete Tour  : 5 : User, System
""",
    "mindmap.png": """
mindmap
  Root((Mind Map))
    Origins
      Long history
      Popularised by
    Research
      On effectiveness
      On features
    Tools
      Pen and paper
      Mermaid
""",
}


def main():
    out_dir = Path(__file__).resolve().parent.parent / "outputs" / "mermaid_smoke"
    out_dir.mkdir(parents=True, exist_ok=True)
    palette = Palette.from_hex("#2563EB")
    failures = []
    for name, code in SAMPLES.items():
        path = out_dir / name
        try:
            d = parse(code)
            render_to_png(d, output=path, palette=palette)
            print(f"  OK  {name:24}  kind={d.kind.value:10}  nodes={len(d.nodes):2}  edges={len(d.edges):2}")
            if d.warnings:
                print(f"      warnings: {d.warnings}")
        except Exception as e:
            print(f"  FAIL {name}: {e}")
            failures.append((name, e))

    print(f"\nWrote {len(SAMPLES) - len(failures)} diagrams to {out_dir}")
    if failures:
        print(f"{len(failures)} failures")
        sys.exit(1)


if __name__ == "__main__":
    main()
