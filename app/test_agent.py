import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import traceback

from agents.assistant import AssistantChat


def test():
    try:
        print("Initializing AssistantChat...")
        chat = AssistantChat(verbose=True)
        print("AssistantChat initialized.")

        print("Sending message...")
        # Note: This might fail if LLM is not ready, but we want to see if LangChain fails first
        response = chat.chat("Who are you?")
        print(f"Response: {response}")
    except Exception:
        traceback.print_exc()


if __name__ == "__main__":
    test()
