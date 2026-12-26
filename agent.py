import re
import asyncio

from typing import TypedDict, NotRequired
from langgraph.graph import StateGraph, START, END

from rag_chatbot import answer_question
from mcp_client import get_leave_balance_mcp


# Define shared agent state
class AgentState(TypedDict):

    question: str
    user_id: str
    route: NotRequired[str]
    answer: NotRequired[str]


# Decide which component to use
def router(state: AgentState):

    question = state["question"].lower()

    balance_words = [
        "balance",
        "remaining",
        "left"
    ]

    if "leave" in question and (
        any(word in question for word in balance_words)
        or re.search(r"\bemp\d+\b", question)
    ):
        return {"route": "hr"}

    return {"route": "rag"}


# RAG node
def rag_node(state: AgentState):

    answer = answer_question(state["question"])

    return {"answer": answer}


# HR node using MCP
def hr_node(state: AgentState):

    question = state["question"]

    employee_ids = re.findall(
        r"\bEMP\d+\b",
        question.upper()
    )

    if len(set(employee_ids)) > 1:

        return {
            "answer": "Please specify one employee ID."
        }

    if employee_ids:

        target_id = employee_ids[0]

    elif re.search(r"\b(my|i|me)\b", question.lower()):

        target_id = state["user_id"]

    else:

        return {
            "answer": "Please specify your own balance or an employee ID."
        }

    # Call the HR tool through MCP
    print("Calling HR tool via MCP...")

    try:

        result = asyncio.run(
            get_leave_balance_mcp(
                user_id=state["user_id"],
                target_id=target_id
            )
        )

    except Exception:

        return {
            "answer": "The HR service is temporarily unavailable."
        }

    if not isinstance(result, dict):

        return {
            "answer": "Invalid response from the HR service."
        }

    if not result.get("ok"):

        return {
            "answer": result.get("error", "HR request failed.")
        }

    answer = (
        f"Employee: {result['name']}\n"
        f"Annual leave remaining: {result['annual_leave']} days\n"
        f"Sick leave remaining: {result['sick_leave']} days"
    )

    return {"answer": answer}


# Build LangGraph workflow
workflow = StateGraph(AgentState)

workflow.add_node("router", router)
workflow.add_node("rag", rag_node)
workflow.add_node("hr", hr_node)

workflow.add_edge(START, "router")

workflow.add_conditional_edges(
    "router",
    lambda state: state["route"],
    {
        "rag": "rag",
        "hr": "hr"
    }
)

workflow.add_edge("rag", END)
workflow.add_edge("hr", END)

agent = workflow.compile()


# Run interactive agent
if __name__ == "__main__":

    current_user = "EMP001"

    print("Welcome to Saathi Enterprise AI!")
    print(f"Current user: {current_user}")

    while True:

        question = input("\nYou: ").strip()

        if question.lower() == "exit":
            break

        if not question:
            continue

        result = agent.invoke({
            "question": question,
            "user_id": current_user
        })

        print("Route:", result["route"])
        print("Saathi:", result["answer"])