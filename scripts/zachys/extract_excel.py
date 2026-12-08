import pandas as pd
import os

def extract_excel_data(file_path):
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"The file {file_path} does not exist.")
    
    df = pd.read_excel(file_path, sheet_name='Sheet1', engine='xlrd', header=2)
    
    row_num = 0
    size = set()
    for index, row in df.iterrows():
        

        size.add(row.get("Size", "").strip())
        

    print(size)

if __name__ == "__main__":
    file_path = "spirits_auction.xls"
    
    extract_excel_data(file_path)