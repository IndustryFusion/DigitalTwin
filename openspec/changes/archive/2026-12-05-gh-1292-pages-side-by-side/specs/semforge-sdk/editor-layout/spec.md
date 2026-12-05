## ADDED Requirements

### Requirement: The Main page and a test case page open side by side
The Main model page and a test case page SHALL each have a panel of their own, so that both can be open at the same time. Opening one SHALL NOT close the other. An action on the page (an edit, a paste, a reveal, a jump) SHALL apply to the page in front, else to the one shown last. A change to the package SHALL refresh both. Deleting the test case shown SHALL close its page and leave the Main page open.

#### Scenario: Both open
- **WHEN** the Main page is open and the user opens a test case
- **THEN** the test case opens in a second tab, and the Main page stays open

#### Scenario: Opened again
- **WHEN** the Main page and a test case are open and the user opens the Main page again
- **THEN** the test case page stays open

#### Scenario: The page in front answers
- **WHEN** both are open and the user goes to the Main page and edits a value on it
- **THEN** the edit applies to the Main page

#### Scenario: A deleted test case
- **WHEN** both are open and the user deletes the test case shown
- **THEN** its page closes, and the Main page stays open
