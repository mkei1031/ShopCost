import streamlit as st
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
import altair as alt
import datetime
import numpy as np

# --- 設定 ---
SPREADSHEET_NAME = "店舗コスト管理表"

# 店舗ごとのオープン日定義（これより前の日付のデータは除外）
STORE_OPEN_DATES = {
    "武蔵小山": "2025-11-04",
    "恵比寿": "2025-10-01",
    "立川": "2025-05-01",
    "東京八重洲": "2024-12-05",
    "銀座": "2024-07-15",
    "飯田橋": "2024-06-10",
    "学芸大学": "2024-06-05"
}

# --- 1. 認証とデータ取得 ---
def get_gspread_client():
    scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
    try:
        creds_dict = dict(st.secrets["gcp_service_account"])
        creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    except:
        creds = ServiceAccountCredentials.from_json_keyfile_name('secret_key.json', scope)
    client = gspread.authorize(creds)
    return client

def load_data(sheet_name):
    client = get_gspread_client()
    try:
        sheet = client.open(SPREADSHEET_NAME).worksheet(sheet_name)
        data = sheet.get_all_values()
        if not data: return pd.DataFrame()
        headers = data.pop(0)
        return pd.DataFrame(data, columns=headers)
    except Exception as e:
        st.warning(f"シート「{sheet_name}」の読み込み中にエラーが発生しました: {e}")
        return pd.DataFrame()

def append_data(sheet_name, df):
    client = get_gspread_client()
    sheet = client.open(SPREADSHEET_NAME).worksheet(sheet_name)
    sheet.append_rows(df.values.tolist())

def overwrite_all_data(sheet_name, df):
    client = get_gspread_client()
    sheet = client.open(SPREADSHEET_NAME).worksheet(sheet_name)
    sheet.clear()
    header = df.columns.tolist()
    data = df.values.tolist()
    sheet.update(range_name='A1', values=[header] + data)

# --- 2. データ処理ロジック ---
def extract_store(row):
    text = str(row['配送先住所']) + " " + str(row['発注番号'])
    
    # 除外キーワード
    exclude_keywords = ["白子","伊東","九十九里","いすみ市","伊豆","青木","富岡"]
    for keyword in exclude_keywords:
        if keyword in text:
            return None
            
    stores = ["立川", "上野", "銀座", "学芸大学", "学大","ニュー新橋ビル", "新宿東口", "新宿三丁目", 
              "渋谷駅前", "飯田橋", "東京八重洲", "八重洲", "武蔵小山", "新宿西口", "秋葉原", "池袋", "恵比寿", "渋谷"]
    
    for store in stores:
        if store in text:
            if store == "新宿三丁目": return "新宿東口"
            if store == "八重洲": return "東京八重洲"
            if store == "学大": return "学芸大学"
            return store
            
    return "その他本部等"

def classify_item_with_master(product_name, master_df):
    if master_df.empty:
        return "未分類(マスタなし)"
    for index, row in master_df.iterrows():
        keyword = str(row['キーワード'])
        category = str(row['カテゴリ'])
        if keyword and keyword in str(product_name):
            return category
    return "未分類"

def safe_convert_numeric(series):
    s = series.astype(str).str.replace(',', '', regex=False)
    s = pd.to_numeric(s, errors='coerce')
    s = s.replace([np.inf, -np.inf], 0).fillna(0)
    return s

def filter_pre_open_data(df):
    df['temp_date'] = pd.to_datetime(df['日付'], errors='coerce')
    indices_to_drop = []
    
    for idx, row in df.iterrows():
        store = row['店舗']
        date = row['temp_date']
        
        if pd.isna(date) or not store:
            continue
            
        if store in STORE_OPEN_DATES:
            open_date = pd.to_datetime(STORE_OPEN_DATES[store])
            if date < open_date:
                indices_to_drop.append(idx)
    
    df_filtered = df.drop(indices_to_drop)
    df_filtered = df_filtered.drop(columns=['temp_date'])
    return df_filtered, len(indices_to_drop)

# --- 3. アプリケーション画面 ---
st.title("店舗コスト管理ダッシュボード")

tab1, tab2, tab3 = st.tabs(["📊 ダッシュボード", "📂 データアップロード", "⚙️ 仕訳マスタ確認"])

# --- タブ1: ダッシュボード ---
with tab1:
    st.header("コスト分析")
    if st.button("データを更新する"):
        st.cache_data.clear()

    try:
        with st.spinner("データを読み込んでいます..."):
            df_amazon = load_data("Amazon実績")
            df_manual = load_data("手入力経費")
        
        if not df_amazon.empty and '金額' in df_amazon.columns:
            df_amazon['金額'] = safe_convert_numeric(df_amazon['金額'])
            df_amazon['ソース'] = 'Amazon'
        
        if not df_manual.empty and '金額' in df_manual.columns:
            df_manual['金額'] = safe_convert_numeric(df_manual['金額'])
            df_manual['ソース'] = '手入力'
            
        df_all = pd.concat([df_amazon, df_manual], ignore_index=True)
        
        if not df_all.empty:
            df_all['年月'] = pd.to_datetime(df_all['日付'], errors='coerce').dt.strftime('%Y-%m')
            df_all = df_all.dropna(subset=['年月'])
            
            col_filter1, col_filter2 = st.columns(2)
            store_list = ["全店舗"] + list(df_all['店舗'].unique())
            selected_store = col_filter1.selectbox("店舗を選択", store_list)
            
            month_list = sorted([m for m in df_all['年月'].unique() if pd.notna(m)], reverse=True)
            
            if selected_store == "全店舗":
                selected_month = col_filter2.selectbox("表示月を選択", month_list)
                df_view = df_all[df_all['年月'] == selected_month]
                st.subheader(f"📅 {selected_month} の店舗別コスト比較")
                x_axis = alt.X('店舗', sort='-y')
                tooltip = ['店舗', 'カテゴリ', '金額']
            else:
                col_filter2.info("💡 特定店舗を選択中は、過去の推移を表示します。")
                df_view = df_all[df_all['店舗'] == selected_store]
                st.subheader(f"📈 {selected_store} の月次コスト推移")
                x_axis = alt.X('年月', sort=None)
                tooltip = ['年月', 'カテゴリ', '金額']

            total_cost = df_view['金額'].sum()
            st.metric(label="期間合計コスト", value=f"¥{int(total_cost):,}")

            try:
                if selected_store == "全店舗":
                    group_keys = ['店舗', 'カテゴリ']
                else:
                    group_keys = ['年月', 'カテゴリ']
                
                chart_data = df_view.groupby(group_keys)['金額'].sum().reset_index()
                chart_data['金額'] = safe_convert_numeric(chart_data['金額'])
                
                if not chart_data.empty:
                    chart = alt.Chart(chart_data).mark_bar().encode(
                        x=x_axis,
                        y='金額',
                        color='カテゴリ',
                        tooltip=tooltip
                    ).interactive()
                    st.altair_chart(chart, use_container_width=True)
                else:
                    st.info("データがありません。")
            except Exception as chart_error:
                st.error(f"グラフエラー: {chart_error}")
            
            try:
                pivot_index = '店舗' if selected_store == "全店舗" else '年月'
                pivot_table = df_view.pivot_table(index=pivot_index, columns='カテゴリ', values='金額', aggfunc='sum', fill_value=0)
                if pivot_index == '年月':
                    pivot_table = pivot_table.sort_index(ascending=False)
                st.write("▼ 詳細内訳")
                st.dataframe(pivot_table.style.format("¥{:,}"))
            except:
                st.dataframe(df_view)
        else:
            st.info("データがありません。")
    except Exception as e:
        st.error(f"システムエラー: {e}")

# --- タブ2: CSVアップロード ---
with tab2:
    st.header("Amazon CSV取込")
    overwrite_mode = st.checkbox("⚠️ すでに登録済みの注文番号があれば、情報を上書き更新する")
    uploaded_file = st.file_uploader("Amazonの注文履歴CSVをアップロード", type="csv")
    
    if uploaded_file:
        try:
            df_csv = pd.read_csv(uploaded_file)
            
            # ★追加: 「注文状況」が「終了」のものだけにフィルタリング
            if '注文状況' in df_csv.columns:
                original_count = len(df_csv)
                df_csv = df_csv[df_csv['注文状況'] == '終了']
                filtered_count = original_count - len(df_csv)
                if filtered_count > 0:
                    st.info(f"ℹ️ 注文状況が「終了」以外のデータ（キャンセル等） {filtered_count} 件を除外しました。")
            
            df_master = load_data("仕訳マスタ")
            
            df_processed = pd.DataFrame()
            df_processed['日付'] = pd.to_datetime(df_csv['注文日']).dt.strftime('%Y-%m-%d')
            df_processed['店舗'] = df_csv.apply(extract_store, axis=1)
            df_processed['商品名'] = df_csv['商品名']
            df_processed['金額'] = df_csv['商品および配送料の合計（税込）']
            st.info("仕訳マスタに基づいて分類中...")
            df_processed['カテゴリ'] = df_csv['商品名'].apply(lambda x: classify_item_with_master(x, df_master))
            df_processed['注文番号'] = df_csv['注文番号']
            
            # 除外処理
            initial_count = len(df_processed)
            df_processed = df_processed.dropna(subset=['店舗'])
            excluded_白子_count = initial_count - len(df_processed)
            
            # オープン前除外
            df_processed, excluded_pre_open_count = filter_pre_open_data(df_processed)
            
            if excluded_白子_count > 0:
                st.info(f"📍 除外キーワード（白子など）を含むデータ {excluded_白子_count} 件を除外しました。")
            if excluded_pre_open_count > 0:
                st.info(f"⏳ 店舗オープン前の初期発注データ {excluded_pre_open_count} 件を除外しました。")

            st.dataframe(df_processed.head(3))
            
            btn_label = "データを更新（上書き）" if overwrite_mode else "新規データのみ追加"
            if st.button(btn_label):
                with st.spinner("処理中..."):
                    df_existing = load_data("Amazon実績")
                    if not df_existing.empty and '注文番号' in df_existing.columns:
                        existing_ids = set(df_existing['注文番号'].unique())
                        new_ids = set(df_processed['注文番号'].unique())
                        
                        if overwrite_mode:
                            df_kept = df_existing[~df_existing['注文番号'].isin(new_ids)]
                            df_final = pd.concat([df_kept, df_processed], ignore_index=True)
                            overwrite_all_data("Amazon実績", df_final)
                            st.success("更新完了！")
                        else:
                            df_to_add = df_processed[~df_processed['注文番号'].isin(existing_ids)]
                            if not df_to_add.empty:
                                append_data("Amazon実績", df_to_add)
                                st.success(f"{len(df_to_add)} 件追加しました。")
                            else:
                                st.warning("追加対象なし")
                    else:
                        append_data("Amazon実績", df_processed)
                        st.success("登録完了！")
        except Exception as e:
            st.error(f"エラー: {e}")

# --- タブ3: マスタ確認 ---
with tab3:
    st.header("現在の仕訳マスタ")
    if st.button("マスタを再読み込み"):
        st.cache_data.clear()
    try:
        df_master_view = load_data("仕訳マスタ")
        if not df_master_view.empty:
            st.dataframe(df_master_view)
        else:
            st.warning("データなし")
    except:
        st.error("読み込み失敗")