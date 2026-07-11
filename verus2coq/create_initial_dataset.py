import sqlite3
import json
import os
import re
from tqdm import tqdm


CONFIG = {

    "input_database_file": "verus_to_coq.db",

    "output_jsonl_file": "initial_training_set.jsonl"
}


def clean_spec_statement(spec_text: str) -> str:

    if not isinstance(spec_text, str):
        return ""


    cleaned_text = re.split(r'\s*Proof\.', spec_text, flags=re.IGNORECASE | re.DOTALL)[0]

    return cleaned_text.strip()


def create_aligned_training_dataset():

    db_path = CONFIG["input_database_file"]
    output_path = CONFIG["output_jsonl_file"]

    if not os.path.exists(db_path):
        print(f"错误：数据库文件 '{db_path}' 未找到。")
        print("请先运行您的数据清洗和翻译脚本以生成数据库。")
        return

    print(f"正在从 '{db_path}' 读取数据...")

    try:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM translations WHERE status = 'success'")
        total_success = cursor.fetchone()[0]
        if total_success == 0:
            print("数据库中没有找到状态为 'success' 的记录，无法生成训练集。")
            conn.close()
            return

        print(f"发现 {total_success} 条成功转换的记录。")

        cursor.execute("""
            SELECT id, coq_implementation, coq_spec_and_theorem
            FROM translations
            WHERE status = 'success'
        """)

        records = cursor.fetchall()

        print(f"正在将数据转换为目标格式并写入到 '{output_path}'...")
        with open(output_path, 'w', encoding='utf-8') as f:
            for record in tqdm(records, desc="构建对齐的 JSONL 文件"):
                coq_impl = record['coq_implementation']
                raw_spec = record['coq_spec_and_theorem']

                if not coq_impl or not raw_spec:
                    continue


                cleaned_spec = clean_spec_statement(raw_spec)


                data = {
                    "id": record['id'],
                    "description": cleaned_spec,
                    "coq_impl_code": coq_impl.strip(),

                    "rust_code": "",
                    "status": "correct"
                }

                f.write(json.dumps(data, ensure_ascii=False) + '\n')

        conn.close()
        print("\n构建完成！")
        print(f"与您框架对齐的初始训练集已成功保存到: '{output_path}'")

    except sqlite3.Error as e:
        print(f"数据库操作失败: {e}")
    except Exception as e:
        print(f"发生未知错误: {e}")


if __name__ == "__main__":
    create_aligned_training_dataset()
