from langchain_core.prompts import ChatPromptTemplate
from config import EXTRACTOR_MODEL, get_llm
from agents.schemas import ConceptCard

calender_prompt = ChatPromptTemplate.from_messages([
    ("system",
        "You are an calender planner. You will be given a list of tasks and their durations. "
        "Your job is to create a schedule that fits all the tasks into a single day, "
        "starting from 9 AM. The schedule should be in chronological order and"
        " should include the start and end times for each task."),
])  