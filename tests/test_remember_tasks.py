import json
import unittest
from collections import Counter

from service.remember_tasks import REVIEWS, TASKS, check, public


ALL = TASKS + [task for pair in REVIEWS for task in pair]
BY_ID = {task["id"]: task for task in ALL}


class RememberTasksTest(unittest.TestCase):
    def test_progression_and_fresh_reviews(self):
        self.assertEqual([task["kind"] for task in TASKS], ["choice"] * 3 + ["order"] + ["write"] * 6)
        self.assertEqual([task["stage"] for task in TASKS], ["guided"] * 4 + ["mixed"] * 4 + ["story"] * 2)
        self.assertEqual([len(pair) for pair in REVIEWS], [2] * 5)
        self.assertTrue(all(t["stage"] == "review" for pair in REVIEWS for t in pair))
        self.assertEqual({t["skill"] for t in ALL}, {"meaning", "time", "transfer"})
        for key in ["id", "context", "example"]:
            self.assertEqual(len({t[key] for t in ALL}), len(ALL))
        self.assertIn("tickets", TASKS[-1]["scene"])
        self.assertIn("tickets", TASKS[-2]["scene"])

    def test_public_is_a_copy_without_answer_or_patterns(self):
        for task in ALL:
            with self.subTest(key=task["id"]):
                card = public(task)
                fields = {"id", "kind", "skill", "stage", "context", "prompt", "options"}
                if task["stage"] == "guided":
                    fields.add("hint")
                    self.assertTrue(card["hint"])
                if task["stage"] == "story":
                    fields.add("scene")
                    self.assertEqual(card["scene"].count("…"), 1)
                self.assertEqual(set(card), fields)
                self.assertNotIn(task["example"], json.dumps(card, ensure_ascii=False))
                for key in ("context", "hint", "scene"):
                    self.assertNotRegex(card.get(key, ""), r"[:;]")
                self.assertRegex(card["id"], r"^[a-z0-9_]+$")
                self.assertIsNot(card["options"], task["options"])
                if card["kind"] == "write":
                    self.assertEqual((card["prompt"], card["options"]), ("", []))
                self.assertCorrect(task["id"], task["answer"])

    def assertCorrect(self, key, text):
        result = check(BY_ID[key], text)
        self.assertIs(result["correct"], True, (key, text, result))
        self.assertNotIn("uncertain", result)
        self.assertTrue(result["why"])
        self.assertNotRegex(result["why"], r"[:;]")
        self.assertEqual(result["example"], BY_ID[key]["example"])

    def assertExplained(self, key, text, word):
        result = check(BY_ID[key], text)
        self.assertIs(result["correct"], False, (key, text))
        self.assertNotIn("uncertain", result, (key, text))
        self.assertIn(word, result["why"])
        self.assertNotRegex(result["why"] + result.get("tip", ""), r"[:;]")

    def test_all_choice_options_receive_distinct_feedback(self):
        for task in TASKS[:3]:
            card = public(task)
            self.assertEqual(card["prompt"].count("___"), 1)
            self.assertEqual(len(set(card["options"])), 3)
            results = [check(task, option) for option in card["options"]]
            self.assertEqual(sum(r["correct"] for r in results), 1)
            self.assertEqual(len({r["why"] for r in results}), 3)
            self.assertEqual(task["example"], card["prompt"].replace("___", task["answer"]))
            self.assertFalse(check(task, task["example"])["correct"])

    def test_order_requires_correct_sequence_of_all_tokens(self):
        task = TASKS[3]
        options = public(task)["options"]
        self.assertEqual(Counter(" ".join(options).split()), Counter(task["answer"].split()))
        self.assertFalse(check(task, " ".join(options))["correct"])
        self.assertCorrect("ticket", "I didn’t remember paying for the ticket.")
        self.assertExplained("ticket", "I remember didn't paying for the ticket", "didn’t")

    def test_write_variants_and_negative_contractions(self):
        examples = {
            "keys": ["  i REMEMBER   putting   my keys\ninto the bag! ", "I recall placing my keys in my bag.",
                     "I can still remember putting the keys in my purse."],
            "link": ["I did not forget to send the link to her.", "I didn’t forget to text her a link.",
                     "I remembered to share the link with her."],
            "map": ["We stopped in order to check our map."],
            "bottles": ["We've stopped buying water in bottles."],
            "station": ["I didn't forget to take them with me!", "I remembered to pack our tickets."],
            "light": ["I don't remember turning it off.", "I can’t remember switching the kitchen light off!",
                      "I do not remember whether I turned off the light in the kitchen.",
                      "I cannot remember if I've switched it off."],
            "room_now": ["I don ’ t remember reserving this room", "I do not remember booking the hotel room."],
            "room_then": ["I did not remember booking the room.", "Back then, I couldn't recall reserving this room."],
            "call": ["I didn't forget to ring him.", "I remembered to give him a call."],
            "badge": ["I remember handing the badge to her."],
            "coat": ["At that moment, I didn't remember that I had left the coat there."],
            "file": ["I can't remember whether I uploaded this file onto the server."],
            "price": ["We stopped talking about the price."],
            "report": ["She didn't forget to send the report to me."],
            "schedule": ["I still remember looking at the timetable."],
            "alarm": ["I didn't forget to set my alarm clock, but I can’t remember switching it off."],
        }
        self.assertEqual(set(examples), {task["id"] for task in ALL if task["kind"] == "write"})
        for key, answers in examples.items():
            for text in answers:
                with self.subTest(key=key, text=text):
                    self.assertCorrect(key, text)

    def test_time_of_recollection_and_different_kinds_of_negation(self):
        present = "I don't remember booking this room."
        past = "I didn't remember booking this room."
        self.assertCorrect("room_now", present)
        self.assertCorrect("room_then", past)
        self.assertExplained("room_now", past, "сейчас")
        self.assertExplained("room_then", present, "тогда")
        self.assertExplained("room_now", "I remember booking this room", "отрицание")
        self.assertExplained("light", "I didn't remember turning it off", "сейчас")
        self.assertExplained("light", "I didn't remember to turn it off", "забыл выключить")
        self.assertExplained("keys", "I don't remember putting my keys into my bag", "отрицание")
        self.assertExplained("keys", "I remembered putting the keys in my bag", "сейчас")
        self.assertExplained("station", "I forgot to bring the tickets", "забыли")
        self.assertExplained("link", "I don’t forget to send her a link", "привычке")
        self.assertExplained("call", "I didn't remember to ring him", "забыли")
        self.assertExplained("alarm", "I remembered to set the alarm but I didn't remember turning it off", "После but")

    def test_bare_infinitive_and_wrong_forms(self):
        cases = [
            ("keys", "I remember put the keys in the bag.", "-ing"),
            ("light", "I don't remember turn off the kitchen light.", "-ing"),
            ("room_then", "I didn't remember book the room.", "-ing"),
            ("file", "I don't remember upload this file to the server.", "-ing"),
            ("badge", "I remember give her my pass.", "-ing"),
            ("link", "I remembered send her the link.", "to"),
            ("station", "I didn't forget bring the tickets.", "to"),
            ("link", "I remembered to sending her the link.", "начальной"),
            ("link", "I remembered to sent her the link.", "начальная"),
            ("report", "She didn't forgot to send me the report.", "вспомогательным"),
            ("schedule", "I remembered to check the schedule.", "задаче"),
            ("link", "I remember sending the link to her.", "эпизод"),
            ("light", "I don't remember switching off it", "между"),
            ("map", "We stopped looking at the map.", "перестали"),
            ("bottles", "We stopped to buy bottled water.", "остановились"),
            ("price", "We stopped discussing about the price.", "about"),
        ]
        for key, text, word in cases:
            with self.subTest(key=key):
                self.assertExplained(key, text, word)

    def test_missing_recipient(self):
        self.assertExplained("link", "I remembered to send the link", "her")
        self.assertExplained("link", "I remembered to send she the link", "her")
        self.assertExplained("link", "I remembered to send the link to him", "her")
        self.assertExplained("report", "She didn't forget to email a report", "me")
        self.assertExplained("call", "I didn't forget to call", "him")
        self.assertExplained("call", "I didn't forget to call to him", "второго to")
        self.assertExplained("badge", "I remember giving the badge", "her")

    def test_no_substring_credit_or_confident_rejection_of_unrecognized_answers(self):
        for answer in ("I have a vivid memory of putting them there.", "I remember putting my keys in my bag or not.",
                       "I remember putting my keys on the table.", "Совсем другой вариант", "", "?!"):
            result = check(BY_ID["keys"], answer)
            self.assertFalse(result["correct"])
            self.assertIs(result["uncertain"], True)
            self.assertTrue(result["tip"])
            self.assertIn("другие переводы", result["why"])
        self.assertFalse(check(BY_ID["light"], "I don't remember turning it on")["correct"])
        self.assertFalse(check(BY_ID["link"], "I remembered to send him a link")["correct"])
