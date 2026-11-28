import pytest
from app.database.connection import Database
from app.database.repositories.terms import TermsRepository
from app.database.repositories.subjects import SubjectsRepository
from app.database.repositories.topics import TopicsRepository
from app.database.repositories.questions import QuestionsRepository
from app.models.schemas import TermCreate, SubjectCreate, TopicCreate, QuestionBankCreate, QuestionCreate, TestCaseBase

def test_saving_and_retrieving_terms(temp_db: Database):
    """Test 4: Academic terms creation, active flag switching, and retrieval."""
    repo = TermsRepository(temp_db)
    
    # Active term was seeded in 002
    active = repo.get_active()
    assert active is not None
    assert active["id"] == "term-1-fall-2026"
    assert active["is_active"] == 1
    
    # Create a new active term (Spring 2027)
    new_term = TermCreate(
        id="term-2-spring-2027",
        name="Term 2 / Spring 2027",
        start_date="2027-01-15",
        end_date="2027-05-30",
        is_active=True
    )
    repo.create(new_term)
    
    # Verify new term is active and previous term is now deactivated
    active_now = repo.get_active()
    assert active_now is not None
    assert active_now["id"] == "term-2-spring-2027"
    
    old_term = repo.get_by_id("term-1-fall-2026")
    assert old_term["is_active"] == 0

def test_saving_and_retrieving_topics(temp_db: Database):
    """Test 5: Topics, subtopics, prerequisites, and learning status."""
    repo = TopicsRepository(temp_db)
    
    # Verify seeded topics for IPS Java
    topics = repo.get_by_subject("ips")
    assert len(topics) >= 5
    
    # Check topic 2
    top2 = repo.get_by_id("top-ips-2")
    assert top2 is not None
    assert "Arrays" in top2["title"]
    assert top2["learning_status"] == "currently_learning"
    assert "top-ips-1" in top2["prerequisites"]
    assert len(top2["subtopics"]) >= 2
    
    # Update learning status
    updated = repo.update_status("top-ips-2", "mastered")
    assert updated["learning_status"] == "mastered"
    
    # Verify persistence
    check_again = repo.get_by_id("top-ips-2")
    assert check_again["learning_status"] == "mastered"

def test_saving_and_retrieving_question_banks_and_questions(temp_db: Database):
    """Test 6: Saving and retrieving question banks and questions with test cases."""
    repo = QuestionsRepository(temp_db)
    
    # Check seeded question banks
    banks = repo.get_banks()
    assert len(banks) >= 3
    
    # Create custom question bank
    bank = repo.create_bank(
        QuestionBankCreate(
            id="bank-test-custom",
            subject_id="ips",
            topic_id="top-ips-2",
            title="Custom Two-Pointer Challenges",
            difficulty="intermediate",
            provenance="classic"
        )
    )
    assert bank["id"] == "bank-test-custom"
    
    # Create custom question in bank
    q = repo.create_question(
        QuestionCreate(
            id="q-test-two-sum",
            question_bank_id="bank-test-custom",
            subject_id="ips",
            topic_id="top-ips-2",
            title="Two Sum II - Input Array Is Sorted",
            problem_statement="Find two numbers such that they add up to a specific target number.",
            type="coding",
            difficulty="intermediate",
            starter_code="class Solution { public int[] twoSum(int[] numbers, int target) { return new int[]{}; } }",
            time_complexity="O(n)",
            space_complexity="O(1)",
            hints=["Use two pointers from left and right."],
            test_cases=[
                TestCaseBase(input="numbers = [2,7,11,15], target = 9", expected_output="[1,2]", is_hidden=False),
                TestCaseBase(input="numbers = [2,3,4], target = 6", expected_output="[1,3]", is_hidden=False)
            ]
        )
    )
    
    assert q["id"] == "q-test-two-sum"
    assert len(q["test_cases"]) == 2
    assert q["hints"] == ["Use two pointers from left and right."]
    
    # Retrieve question by ID
    retrieved = repo.get_by_id("q-test-two-sum")
    assert retrieved is not None
    assert retrieved["title"] == "Two Sum II - Input Array Is Sorted"
    assert len(retrieved["test_cases"]) == 2

