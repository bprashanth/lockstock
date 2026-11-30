#!/usr/bin/env python3
"""Writes a synthetic NGO household survey (no real people) to tests/fixtures/household_survey.xlsx,
and the list of its private values to tests/fixtures/household_survey.private.json for the wire audit."""
import json
import random
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

random.seed(7)
OUT = Path(__file__).resolve().parent / 'fixtures'
OUT.mkdir(exist_ok=True)

FIRST = ['Sunita', 'Rekha', 'Meena', 'Lakshmi', 'Kavita', 'Savitri', 'Pooja', 'Anjali', 'Radha', 'Shobha',
         'Ramesh', 'Suresh', 'Mahesh', 'Ganesh', 'Prakash', 'Vijay', 'Santosh', 'Dilip', 'Anil', 'Raju']
LAST = ['Gaikwad', 'Shinde', 'Pawar', 'Kamble', 'Jadhav', 'Bhosale', 'Waghmare', 'Salunkhe', 'Mane', 'Kale']
VILLAGES = ['Pimpalgaon', 'Shirwal', 'Ambegaon', 'Khandala', 'Velhe', 'Bhor']
WARDS = ['Ward 3', 'Ward 7', 'Ward 12']
NOTES = ['{n} works as a daily wage labourer; husband migrated to Pune.',
         'Widow, {n} cares for two children and an elderly mother-in-law.',
         '{n} has a disabled son; needs follow-up from ASHA worker Kusum Thorat.',
         'Loan from moneylender at 5% a month. {n} asked about SHG membership.',
         '{n} lost ration card in the floods. Call neighbour Baban Mhaske on 9822014477.',
         '', 'Household head {n} unwell, TB treatment ongoing.', 'No issues reported.']


def phone():
    p = '9' + ''.join(random.choice('0123456789') for _ in range(9))
    style = random.random()
    return p if style < .5 else ('+91 ' + p[:5] + ' ' + p[5:]) if style < .8 else (p[:5] + '-' + p[5:])


def main():
    wb = Workbook()
    hh = wb.active
    hh.title = 'Households'
    head = ['Household ID', 'Head of household', 'Phone', 'Village', 'Ward', 'Members',
            'Monthly income (Rs)', 'Vulnerability score', 'Widow-headed', 'Disability', 'Field notes']
    hh.append(['Baseline household survey, Maval block (synthetic test data)'])
    hh.append([])
    hh.append(head)
    for c in hh[3]:
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor='DDEBF7')
    private = {'names': [], 'phones': [], 'ids': [], 'villages': VILLAGES, 'incomes': []}
    used = set()
    for i in range(40):
        while True:
            name = random.choice(FIRST) + ' ' + random.choice(LAST)
            if name not in used:
                used.add(name)
                break
        hid = f'MVL-{2025 + i // 20}-{1040 + i * 7:04d}'
        income = random.choice([3500, 4200, 5000, 6100, 7500, 8800, 9600, 11200, 12500, 15800]) + random.randint(0, 9) * 10
        income_cell = income if random.random() < .8 else f'Rs {income:,}'
        widow = random.random() < .25
        dis = random.random() < .2
        score = round(min(10, 9 - income / 2500 + widow * 2 + dis * 1.5 + random.random()), 1)
        note = random.choice(NOTES).format(n=name.split()[0])
        ph = phone()
        hh.append([hid, name, ph, random.choice(VILLAGES), random.choice(WARDS), random.randint(2, 8),
                   income_cell, score, 'Yes' if widow else 'No', 'Y' if dis else '', note])
        private['names'].append(name)
        private['phones'].append(ph)
        private['ids'].append(hid)
        private['incomes'].append(income)
    private['names'] += ['Kusum Thorat', 'Baban Mhaske']
    private['phones'] += ['9822014477']

    pay = wb.create_sheet('Payments')
    pay.append(['Household ID', 'Month', 'Ration (kg)', 'Cash transfer', 'Paid by'])
    for r in range(4, 44, 3):
        for m in ('Sep-2026', 'Oct-2026'):
            pay.append([f'=Households!A{r}', m, random.choice([10, 15, 20]), random.choice([500, 750, 1000]),
                        random.choice(['Kiran (field officer)', 'UPI', 'cash'])])
    pay.append([])
    pay.append(['Total', '', f'=SUM(C2:C{pay.max_row - 1})', f'=SUM(D2:D{pay.max_row - 1})'])

    s = wb.create_sheet('Summary')
    s.append(['Metric', 'Value'])
    s.append(['Households', '=COUNTA(Households!A4:A43)'])
    s.append(['Average score', '=AVERAGE(Households!H4:H43)'])
    s.append(['Widow-headed', '=COUNTIF(Households!I4:I43,"Yes")'])
    s.append(['Average members', '=AVERAGE(Households!F4:F43)'])
    wb.save(OUT / 'household_survey.xlsx')
    (OUT / 'household_survey.private.json').write_text(json.dumps(private, indent=1))
    print(OUT / 'household_survey.xlsx')


if __name__ == '__main__':
    main()
