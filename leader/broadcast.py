import pandas as pd
import requests
from config import LEADER_NODE

df = pd.read_excel("excel2.xlsx")  # Read initial alerts

for idx, row in df.iterrows():
    alert = f"{row['Alert Message']} | {row['Time']}"

    try:
        resp = requests.post(
            LEADER_NODE + "/add_alert",
            json={"alert": alert},
            timeout=10
        )

        result = resp.json()
        print(f"{idx+1}: {result}")

    except Exception as e:
        print(f"{idx+1}. Error:", e)

print("\n✔ Import complete. DO NOT run this script again unless needed.")

