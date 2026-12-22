"""Random nicks, never the same one twice (owner, 2026-12-22).

Mirror of DarkClaw's nickmaker.js: a first name from a large list, in one of
many shapes the room's own people use, always with a number (a bare name is
often somebody's registered nick), never 18-or-under and never 69.
"""
from __future__ import annotations

import random
from typing import Callable

INDIAN = ["Aarohi","Aadhya","Ananya","Anika","Anvi","Avni","Bhavna","Charu","Chhavi","Damini","Diya","Disha","Esha","Gauri","Himani","Ira","Ishita","Ishani","Jhanvi","Juhi","Kajal","Kavya","Khushi","Kriti","Kritika","Lavanya","Madhuri","Mahira","Mansi","Meera","Mehak","Mira","Mitali","Myra","Naina","Nandini","Navya","Neha","Nidhi","Nisha","Nitya","Pallavi","Pari","Pooja","Prachi","Pragya","Prisha","Radhika","Ragini","Rashi","Rhea","Ridhi","Rimjhim","Ritika","Riya","Ruhi","Saanvi","Sakshi","Saloni","Sara","Sejal","Shivani","Shreya","Shruti","Simran","Sonal","Sonali","Suhani","Tanvi","Tanya","Tara","Trisha","Urvi","Vaani","Vandana","Vanshika","Vidhi","Yamini","Zoya","Aanya","Aashi","Akshara","Amaira","Anaya","Anushka","Aparna","Arpita","Avantika","Bani","Chandni","Deepika","Devika","Ekta","Garima","Gunjan","Ishika","Jiya","Kashvi","Kiara","Komal","Lata","Malini","Mahi","Muskan","Nayra","Nikita","Niyati","Palak","Pihu","Preeti","Priyanka","Rachna","Rakhi","Rani","Roshni","Ruchika","Rupal","Sana","Sanjana","Shalini","Sharvi","Sia","Smriti","Sneh","Sonam","Srishti","Swati","Tamanna","Tisha","Trupti","Vaishnavi","Vrinda","Yashvi","Zara","Inaya","Mehr","Naaz","Rubi","Heer","Kiran","Pavni","Ishaani","Anahita","Ahana","Aditi","Mrinal"]
WESTERN = ["Emma","Olivia","Ava","Sophia","Mia","Amelia","Harper","Evelyn","Abigail","Emily","Ella","Elizabeth","Camila","Luna","Sofia","Avery","Mila","Aria","Scarlett","Penelope","Layla","Chloe","Victoria","Madison","Eleanor","Grace","Nora","Riley","Zoey","Hannah","Hazel","Lily","Ellie","Violet","Lillian","Zoe","Stella","Aurora","Natalie","Emilia","Everly","Leah","Aubrey","Willow","Addison","Lucy","Audrey","Bella","Nova","Brooklyn","Paisley","Savannah","Claire","Skylar","Isla","Genesis","Naomi","Elena","Caroline","Eliana","Anna","Maya","Valentina","Ruby","Kennedy","Ivy","Ariana","Aaliyah","Cora","Madelyn","Alice","Kinsley","Hailey","Gabriella","Allison","Gianna","Serenity","Samantha","Sarah","Autumn","Quinn","Eva","Piper","Sophie","Sadie","Delilah","Josephine","Nevaeh","Adeline","Arya","Emery","Lydia","Clara","Vivian","Madeline","Peyton","Julia","Rylee","Brielle","Reagan","Natalia","Jade","Athena","Maria","Leilani","Everleigh","Liliana","Melanie","Mackenzie","Hadley","Raelynn","Kaylee","Rose","Arianna","Isabelle","Melody","Eliza","Lyla","Katherine","Aubree","Adalynn","Kylie","Faith","Mary","Margaret","Ximena","Iris","Alexandra","Jasmine","Charlie","Amaya","Taylor","Isabel","Ashley","Khloe","Ryleigh","Alexa","Amara","Valeria","Andrea","Parker","Norah","Eden","Elliana","Brianna","Emersyn","Valerie","Anastasia","Eloise","Emerson","Cecilia","Remi","Josie","Alina","Reese","Bailey","Lucia","Adalyn","Molly","Ayla","Sara","Daisy","London","Jordyn","Esther","Genevieve","Harmony","Annabelle","Alyssa","Ariel","Aliyah","Londyn","Juliana","Morgan","Summer","Juliette","Trinity","Callie","Sienna","Blakely","Alaia","Kayla","Teagan","Alaina","Brynlee","Finley","Catalina","Sloane","Rachel","Lilly","Ember","Kimberly","Juniper","Sydney","Arabella","Gemma","Jessica","Olive","Zara","Holly","Paige","Jenna","Megan","Lauren","Amber","Kelsey","Tessa","Rebecca","Jess","Megs","Becca","Kat","Abby","Maddie","Tori","Lexi","Liv","Bree"]
_MIDDLE = {"indian": ["Rani", "Devi", "Kaur", "Priya", "Sri", "Jaan", "Pari", "Raj", "Sona", "Mehr"],
           "western": ["Rose", "Mae", "Jo", "Lynn", "Grace", "Belle", "Jade", "Ann", "Kay", "Skye"]}
_LETTERS = "abcdefghijklmnoprstvwyz"


def _num(r: random.Random, three: bool = False) -> str:
    while True:
        n = r.randint(100, 999) if three else r.randint(19, 99)
        if "69" not in str(n):
            return str(n)


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:].lower()


def _shapes():
    L = _LETTERS
    return [
        lambda n, r, m: f"{_cap(n)}{_num(r)}",
        lambda n, r, m: f"{_cap(n)}{_num(r)}",
        lambda n, r, m: f"{n.lower()}_{_num(r)}",
        lambda n, r, m: f"{n.lower()}{_num(r, True)}",
        lambda n, r, m: f"its{_cap(n)}{_num(r)}",
        lambda n, r, m: f"{n.lower()}{r.choice(L)}{_num(r)}",
        lambda n, r, m: f"{_cap(n)}{r.choice(m)}{_num(r)}",
        lambda n, r, m: f"{n.lower()}{n.lower()[-1] * 2}{_num(r)}",
        lambda n, r, m: f"{_cap(n)}_{r.choice(L).upper()}{_num(r)}",
        lambda n, r, m: f"{n.lower()}__{_num(r)}",
        lambda n, r, m: f"x{_cap(n)}x{_num(r)}",
        lambda n, r, m: f"{_cap(n)}-{_num(r)}",
    ]


class NickMaker:
    def __init__(self, culture: str = "indian", avoid: Callable[[str], bool] | None = None,
                 max_len: int = 30, rnd: random.Random | None = None) -> None:
        self.names = INDIAN if culture == "indian" else WESTERN
        self.middles = _MIDDLE["indian" if culture == "indian" else "western"]
        self.avoid = avoid or (lambda _n: False)
        self.max_len = max_len
        self.r = rnd or random.Random()
        self.used: set[str] = set()
        self.last_name = ""
        self._shapes = _shapes()

    def next(self, except_nick: str = "") -> str:
        ex = "".join(ch for ch in except_nick.lower() if ch.isalpha())
        for _ in range(200):
            name = self.r.choice(self.names)
            if name.lower() == self.last_name or (ex and ex.startswith(name.lower())):
                continue
            nick = self.r.choice(self._shapes)(name, self.r, self.middles)
            if len(nick) > self.max_len or nick.lower() in self.used or self.avoid(nick) or self.avoid(name):
                continue
            self.used.add(nick.lower())
            self.last_name = name.lower()
            return nick
        return ""
