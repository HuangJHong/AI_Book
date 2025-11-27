import sys
import os
import re
import json
from datetime import datetime
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QPushButton, QVBoxLayout, 
    QWidget, QTextEdit, QLineEdit, QLabel, QHBoxLayout, QMessageBox,
    QDialog, QDialogButtonBox, QComboBox, QTabWidget, QScrollArea,
    QFileDialog, QListWidget, QProgressDialog, QCheckBox
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence, QShortcut, QKeyEvent
from openai import OpenAI

# 尝试导入 Memori，如果未安装则设为 None
try:
    from memori import Memori
    MEMORI_AVAILABLE = True
except ImportError:
    Memori = None
    MEMORI_AVAILABLE = False
    print("提示: Memori 未安装，记忆功能将不可用。安装命令: pip install memori")


class ConfigManager:
    """配置文件管理类 - 用于持久化保存API key等配置"""
    CONFIG_FILE = "config.json"
    
    # 默认配置值（兼容OpenAI API格式）
    DEFAULT_BASE_URL = "https://api.openai.com/v1"
    DEFAULT_MODEL_NAME = "gpt-3.5-turbo"
    
    @staticmethod
    def get_config_path():
        """获取配置文件路径"""
        # 配置文件保存在程序运行目录
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), ConfigManager.CONFIG_FILE)
    
    @staticmethod
    def load_config():
        """从配置文件加载所有配置"""
        config_path = ConfigManager.get_config_path()
        try:
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    return config
        except Exception as e:
            print(f"加载配置文件失败: {e}")
        return {}
    
    @staticmethod
    def save_config(config):
        """保存配置到配置文件"""
        config_path = ConfigManager.get_config_path()
        try:
            # 读取现有配置（如果存在）
            existing_config = {}
            if os.path.exists(config_path):
                try:
                    with open(config_path, 'r', encoding='utf-8') as f:
                        existing_config = json.load(f)
                except:
                    existing_config = {}
            
            # 合并配置
            existing_config.update(config)
            
            # 保存到文件
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(existing_config, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            print(f"保存配置文件失败: {e}")
            return False
    
    @staticmethod
    def load_api_key():
        """从配置文件加载API key"""
        config = ConfigManager.load_config()
        return config.get('api_key', '')
    
    @staticmethod
    def save_api_key(api_key):
        """保存API key到配置文件"""
        return ConfigManager.save_config({'api_key': api_key})
    
    @staticmethod
    def get_api_key():
        """获取API key，优先从环境变量，其次从配置文件"""
        # 优先从环境变量获取
        api_key = os.environ.get("OPENAI_API_KEY", "") or os.environ.get("ARK_API_KEY", "")
        if api_key:
            return api_key
        
        # 从配置文件加载
        api_key = ConfigManager.load_api_key()
        if api_key:
            # 同时设置到环境变量，保持兼容性
            os.environ["OPENAI_API_KEY"] = api_key
        return api_key
    
    @staticmethod
    def get_base_url():
        """获取API base URL，从配置文件或使用默认值"""
        config = ConfigManager.load_config()
        return config.get('base_url', ConfigManager.DEFAULT_BASE_URL)
    
    @staticmethod
    def save_base_url(base_url):
        """保存base_url到配置文件"""
        return ConfigManager.save_config({'base_url': base_url})
    
    @staticmethod
    def get_model_name():
        """获取模型名称，从配置文件或使用默认值"""
        config = ConfigManager.load_config()
        return config.get('model_name', ConfigManager.DEFAULT_MODEL_NAME)
    
    @staticmethod
    def save_model_name(model_name):
        """保存model_name到配置文件"""
        return ConfigManager.save_config({'model_name': model_name})
    
    @staticmethod
    def get_memori_database_url(novel_title=None):
        """
        获取 Memori 使用的数据库连接 URL。
        支持在配置中使用 {novel} 作为占位符，例如：
        "memori_database_url": "postgresql://user:pass@localhost/memori_{novel}"
        """
        config = ConfigManager.load_config()
        url = config.get('memori_database_url', '').strip()
        if not url:
            return None
        
        if novel_title and '{novel}' in url:
            safe_title = re.sub(r'[<>:"/\\|?*]', '_', novel_title)
            return url.replace('{novel}', safe_title)
        
        return url


class MemoriManager:
    """Memori 管理器 - 为每本小说创建独立的记忆数据库"""
    
    _instances = {}  # 存储每本小说的 Memori 实例
    _enabled = True  # 全局开关
    _last_error = None  # 记录最近一次初始化错误
    
    @staticmethod
    def is_available():
        """检查 Memori 是否可用"""
        return MEMORI_AVAILABLE
    
    @staticmethod
    def is_enabled():
        """检查 Memori 是否启用"""
        return MemoriManager._enabled and MemoriManager.is_available()
    
    @staticmethod
    def set_enabled(enabled):
        """设置 Memori 是否启用"""
        MemoriManager._enabled = enabled
        MemoriManager._last_error = None
        # 如果禁用，清理所有实例
        if not enabled:
            MemoriManager.clear_all()
    
    @staticmethod
    def get_memori_for_novel(novel_title):
        """为指定小说获取或创建 Memori 实例"""
        if not MemoriManager.is_enabled():
            return None
        
        if not novel_title:
            return None
        
        # 清理小说标题，用于文件名
        safe_title = re.sub(r'[<>:"/\\|?*]', '_', novel_title)
        
        # 如果已存在，直接返回
        if safe_title in MemoriManager._instances:
            return MemoriManager._instances[safe_title]
        
        try:
            # 优先使用配置中的数据库 URL（如果提供）
            database_connect = ConfigManager.get_memori_database_url(novel_title)
            
            if not database_connect:
                # 默认：使用本地 SQLite，每本小说一个数据库
                db_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memori_databases")
                os.makedirs(db_dir, exist_ok=True)
                db_path = os.path.join(db_dir, f"{safe_title}.db")
                database_connect = f"sqlite:///{db_path}"
            
            # 获取 API 配置
            api_key = ConfigManager.get_api_key()
            if not api_key:
                print("警告: API Key 未设置，无法初始化 Memori")
                return None
            
            # 创建 Memori 实例
            # 为避免 SQLite 表达式树过深错误，默认关闭 auto_ingest，仅开启短期工作记忆
            # 如需完整自动检索，可在 config.json 中配置非 SQLite 数据库并根据需要启用
            memori = Memori(
                database_connect=database_connect,
                conscious_ingest=True,   # 短期工作记忆
                auto_ingest=False,       # 关闭自动检索，避免复杂 SQL
                openai_api_key=api_key,
                namespace=safe_title,    # 使用小说名称作为命名空间
            )
            
            # 启用 Memori
            memori.enable()
            
            # 存储实例
            MemoriManager._instances[safe_title] = memori
            
            print(f"Memori 已为小说 '{novel_title}' 初始化，数据库连接: {database_connect}")
            return memori
            
        except Exception as e:
            MemoriManager._last_error = str(e)
            print(f"初始化 Memori 失败: {str(e)}")
            return None
    
    @staticmethod
    def clear_for_novel(novel_title):
        """清理指定小说的 Memori 实例"""
        if not novel_title:
            return
        
        safe_title = re.sub(r'[<>:"/\\|?*]', '_', novel_title)
        if safe_title in MemoriManager._instances:
            try:
                # Memori 没有显式的清理方法，但我们可以从字典中移除
                del MemoriManager._instances[safe_title]
                print(f"已清理小说 '{novel_title}' 的 Memori 实例")
            except Exception as e:
                print(f"清理 Memori 实例失败: {str(e)}")
    
    @staticmethod
    def get_last_error():
        """获取最近一次 Memori 初始化错误信息"""
        return MemoriManager._last_error
    
    @staticmethod
    def clear_all():
        """清理所有 Memori 实例"""
        MemoriManager._instances.clear()
        print("已清理所有 Memori 实例")


class APIConfig:
    """API 配置管理类 - 集中管理所有 API 相关配置，兼容OpenAI API格式"""
    
    # 代理配置（如果需要的话，取消下面的注释并填入您的代理地址）
    # HTTP_PROXY = "http://127.0.0.1:7890"
    # HTTPS_PROXY = "http://127.0.0.1:7890"
    
    @staticmethod
    def get_base_url():
        """获取API base URL，从配置文件读取"""
        return ConfigManager.get_base_url()
    
    @staticmethod
    def get_model_name():
        """获取模型名称，从配置文件读取"""
        return ConfigManager.get_model_name()
    
    @staticmethod
    def get_client(novel_title=None):
        """获取 OpenAI 兼容的客户端（支持任何兼容OpenAI API的服务）
        
        Args:
            novel_title: 小说名称，如果提供且 Memori 启用，将使用该小说的记忆上下文
        """
        # 从配置文件或环境变量获取API key
        api_key = ConfigManager.get_api_key()
        
        if not api_key:
            raise ValueError("API Key 未设置，请在设置中配置 API Key")
        
        # 从配置文件获取base_url
        base_url = ConfigManager.get_base_url()
        
        client_config = {
            "base_url": base_url,
            "api_key": api_key,
        }
        
        # 如果需要代理，取消下面的注释
        # if APIConfig.HTTP_PROXY:
        #     client_config["http_client"] = httpx.Client(proxies={
        #         "http://": APIConfig.HTTP_PROXY,
        #         "https://": APIConfig.HTTPS_PROXY,
        #     })
        
        client = OpenAI(**client_config)
        
        # 如果 Memori 可用且启用，并且提供了小说名称，则初始化 Memori
        if novel_title and MemoriManager.is_enabled():
            memori = MemoriManager.get_memori_for_novel(novel_title)
            if memori:
                # Memori 会自动拦截 OpenAI 客户端的调用
                # 我们只需要确保 Memori 已启用即可
                pass
        
        return client
    
    @staticmethod
    def validate_config():
        """验证 API 配置是否完整"""
        api_key = ConfigManager.get_api_key()
        if not api_key:
            return False, "API Key 未设置"
        
        base_url = ConfigManager.get_base_url()
        model_name = ConfigManager.get_model_name()
        
        if not base_url:
            return False, "Base URL 未设置"
        
        if not model_name:
            return False, "Model Name 未设置"
        
        return True, "配置正常"


class StreamWorker(QThread):
    """在后台线程中处理流式响应"""
    text_chunk = pyqtSignal(str)
    finished_signal = pyqtSignal(str)  # 完成信号，携带完整内容
    error_signal = pyqtSignal(str)  # 错误信号
    
    def __init__(self, messages, novel_title=None):
        super().__init__()
        self.messages = messages
        self.novel_title = novel_title  # 小说名称，用于 Memori
        self.client = None
        self.full_content = ""
    
    def run(self):
        try:
            print("DEBUG: StreamWorker.run 开始执行")
            
            # 获取客户端（如果提供了小说名称，Memori 会自动注入上下文）
            self.client = APIConfig.get_client(novel_title=self.novel_title)
            
            print(f"DEBUG: messages = {self.messages[:100]}...")  # 只打印前100字符
            if self.novel_title and MemoriManager.is_enabled():
                print(f"DEBUG: 使用 Memori 记忆功能，小说: {self.novel_title}")
            
            stream = self.client.chat.completions.create(
                model=APIConfig.get_model_name(),
                messages=self.messages,
                stream=True,
            )
            print("DEBUG: API 调用成功，开始接收流式数据")
            
            for chunk in stream:
                if not chunk.choices:
                    continue
                content = chunk.choices[0].delta.content
                if content:
                    self.full_content += content
                    self.text_chunk.emit(content)
            
            print("DEBUG: 流式数据接收完成")
            # 完成后发射完整内容
            self.finished_signal.emit(self.full_content)
            
        except ConnectionError as e:
            error_msg = f"网络连接错误：无法连接到 API 服务器\n\n请检查：\n1. 网络连接是否正常\n2. 是否需要配置代理\n3. API 服务是否可用\n\n错误详情：{str(e)}"
            print(f"DEBUG: 连接错误: {str(e)}")
            self.error_signal.emit(error_msg)
            self.finished_signal.emit("")
            
        except ValueError as e:
            error_msg = f"配置错误：{str(e)}\n\n请在设置中配置正确的 API Key"
            print(f"DEBUG: 配置错误: {str(e)}")
            self.error_signal.emit(error_msg)
            self.finished_signal.emit("")
            
        except Exception as e:
            # 特殊处理 SQLite 表达式树过深错误（Memori 使用默认 SQLite 时可能触发）
            err_str = str(e)
            if "Expression tree is too large" in err_str:
                # 关闭当前小说的 Memori，并给出友好提示
                try:
                    if hasattr(self, "novel_title") and self.novel_title:
                        MemoriManager.clear_for_novel(self.novel_title)
                    MemoriManager.set_enabled(False)
                except Exception as _inner:
                    print(f"DEBUG: 关闭 Memori 时出错: {_inner}")
                
                error_msg = (
                    "记忆数据库查询过大，触发了 SQLite 的表达式树深度限制。\n\n"
                    "已临时关闭记忆功能（Memori），请重新点击生成按钮。\n"
                    "如需在开启记忆功能的同时避免该错误，建议在 config.json 中配置非 SQLite 的数据库，"
                    "例如 PostgreSQL，并使用 memori_database_url 指定连接。"
                )
            else:
                error_msg = f"API 调用失败：{err_str}\n\n请检查 API Key 是否正确，网络是否畅通"
            
            print(f"DEBUG: 错误发生: {err_str}")
            print(f"DEBUG: 错误类型: {type(e).__name__}")
            import traceback
            traceback.print_exc()
            self.text_chunk.emit(f"\n\n❌ 错误: {err_str}")
            self.error_signal.emit(error_msg)
            self.finished_signal.emit("")


class ArticleViewDialog(QDialog):
    """查看文章对话框"""
    def __init__(self, volume_title, chapter_title, content, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"查看文章 - {chapter_title}")
        self.setGeometry(100, 100, 1000, 700)
        self.volume_title = volume_title
        self.chapter_title = chapter_title
        self.content = content
        self.modified_content = content
        
        layout = QVBoxLayout()
        
        # 标题区域
        title_label = QLabel(f"{volume_title}\n{chapter_title}")
        title_label.setStyleSheet("font-size: 18px; font-weight: bold; padding: 15px; background-color: #E3F2FD; color: #1976D2;")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        
        # 文章内容区域（可编辑）
        self.content_edit = QTextEdit()
        self.content_edit.setPlainText(content)
        self.content_edit.setStyleSheet("""
            QTextEdit {
                font-size: 15px;
                line-height: 1.8;
                padding: 20px;
                border: 2px solid #E0E0E0;
                border-radius: 8px;
                background-color: #FAFAFA;
            }
        """)
        layout.addWidget(self.content_edit)
        
        # 按钮区域
        button_layout = QHBoxLayout()
        
        # 保存按钮
        self.save_btn = QPushButton("💾 保存修改")
        self.save_btn.clicked.connect(self.save_changes)
        self.save_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-weight: bold; font-size: 14px; border-radius: 5px;")
        button_layout.addWidget(self.save_btn)
        
        # 取消按钮
        self.cancel_btn = QPushButton("❌ 关闭")
        self.cancel_btn.clicked.connect(self.close)
        self.cancel_btn.setStyleSheet("background-color: #9E9E9E; color: white; padding: 10px; font-weight: bold; font-size: 14px; border-radius: 5px;")
        button_layout.addWidget(self.cancel_btn)
        
        button_layout.addStretch()
        layout.addLayout(button_layout)
        
        self.setLayout(layout)
    
    def save_changes(self):
        """保存修改"""
        self.modified_content = self.content_edit.toPlainText()
        QMessageBox.information(self, "成功", "修改已保存！")
        self.accept()
    
    def get_content(self):
        """获取修改后的内容"""
        return self.content_edit.toPlainText()


class NovelTypeDialog(QDialog):
    """小说类型管理对话框"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("小说类型管理")
        self.setGeometry(200, 200, 400, 500)
        
        layout = QVBoxLayout()
        
        # 标题
        title_label = QLabel("📝 管理小说类型")
        title_label.setStyleSheet("font-size: 16px; font-weight: bold; padding: 10px; background-color: #E3F2FD; color: #1976D2;")
        layout.addWidget(title_label)
        
        # 输入框和添加按钮
        add_layout = QHBoxLayout()
        self.type_input = QLineEdit()
        self.type_input.setPlaceholderText("输入新的小说类型...")
        add_layout.addWidget(self.type_input)
        
        add_btn = QPushButton("➕ 添加")
        add_btn.clicked.connect(self.add_type)
        add_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 8px; font-weight: bold;")
        add_layout.addWidget(add_btn)
        layout.addLayout(add_layout)
        
        # 类型列表
        self.type_list = QListWidget()
        self.type_list.setStyleSheet("border: 1px solid #ccc; border-radius: 5px;")
        layout.addWidget(self.type_list)
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 删除按钮
        delete_btn = QPushButton("🗑️ 删除选中")
        delete_btn.clicked.connect(self.delete_type)
        delete_btn.setStyleSheet("background-color: #F44336; color: white; padding: 8px; font-weight: bold;")
        button_layout.addWidget(delete_btn)
        
        button_layout.addStretch()
        
        # 关闭按钮
        close_btn = QPushButton("✅ 完成")
        close_btn.clicked.connect(self.accept)
        close_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 8px; font-weight: bold;")
        button_layout.addWidget(close_btn)
        
        layout.addLayout(button_layout)
        self.setLayout(layout)
        
        # 加载现有类型
        self.load_types()
    
    def load_types(self):
        """从文件加载类型列表"""
        try:
            if os.path.exists("novel_types.txt"):
                with open("novel_types.txt", 'r', encoding='utf-8') as f:
                    types = [line.strip() for line in f.readlines() if line.strip()]
                for type_name in types:
                    self.type_list.addItem(type_name)
        except Exception as e:
            print(f"加载类型列表失败: {e}")
    
    def add_type(self):
        """添加新的类型"""
        type_name = self.type_input.text().strip()
        if not type_name:
            QMessageBox.warning(self, "警告", "请输入类型名称！")
            return
        
        # 检查是否已存在
        for i in range(self.type_list.count()):
            if self.type_list.item(i).text() == type_name:
                QMessageBox.warning(self, "警告", f"类型 '{type_name}' 已存在！")
                return
        
        # 添加到列表
        self.type_list.addItem(type_name)
        self.type_input.clear()
        
        # 保存到文件
        self.save_types()
    
    def delete_type(self):
        """删除选中的类型"""
        current_item = self.type_list.currentItem()
        if not current_item:
            QMessageBox.warning(self, "警告", "请先选择一个类型！")
            return
        
        reply = QMessageBox.question(
            self, 
            "确认删除", 
            f"确定要删除 '{current_item.text()}' 吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            self.type_list.takeItem(self.type_list.row(current_item))
            self.save_types()
    
    def save_types(self):
        """保存类型列表到文件"""
        try:
            types = []
            for i in range(self.type_list.count()):
                types.append(self.type_list.item(i).text())
            
            with open("novel_types.txt", 'w', encoding='utf-8') as f:
                for type_name in types:
                    f.write(type_name + '\n')
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败：{str(e)}")
    
    def get_types(self):
        """获取所有类型"""
        types = []
        for i in range(self.type_list.count()):
            types.append(self.type_list.item(i).text())
        return types






class ApiKeyDialog(QDialog):
    """API 配置设置对话框 - 支持OpenAI兼容的API配置"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置 API 配置")
        self.setGeometry(200, 200, 600, 400)
        
        layout = QVBoxLayout()
        
        # 说明文字
        info_label = QLabel("配置将保存到 config.json 文件中，支持任何兼容 OpenAI API 格式的服务")
        info_label.setStyleSheet("color: #666; font-size: 12px; padding: 5px;")
        layout.addWidget(info_label)
        
        # API Key
        api_key_label = QLabel("API Key:")
        layout.addWidget(api_key_label)
        
        self.api_key_input = QLineEdit()
        self.api_key_input.setPlaceholderText("请输入您的 API Key (支持 OpenAI 或兼容服务)")
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        
        # 从配置文件加载当前API key
        current_key = ConfigManager.get_api_key()
        if current_key:
            self.api_key_input.setText(current_key)
        
        layout.addWidget(self.api_key_input)
        
        toggle_layout = QHBoxLayout()
        toggle_btn = QPushButton("👁️ 显示/隐藏")
        toggle_btn.clicked.connect(self.toggle_visibility)
        toggle_btn.setStyleSheet("padding: 5px 10px;")
        toggle_layout.addWidget(toggle_btn)
        toggle_layout.addStretch()
        layout.addLayout(toggle_layout)
        
        # Base URL
        base_url_label = QLabel("Base URL (API 地址):")
        layout.addWidget(base_url_label)
        
        self.base_url_input = QLineEdit()
        self.base_url_input.setPlaceholderText("例如: https://api.openai.com/v1")
        
        # 从配置文件加载当前base_url
        current_base_url = ConfigManager.get_base_url()
        if current_base_url:
            self.base_url_input.setText(current_base_url)
        else:
            self.base_url_input.setText(ConfigManager.DEFAULT_BASE_URL)
        
        layout.addWidget(self.base_url_input)
        
        # Model Name
        model_label = QLabel("Model Name (模型名称):")
        layout.addWidget(model_label)
        
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("例如: gpt-3.5-turbo, gpt-4, DeepSeek-V3.1 等")
        
        # 从配置文件加载当前model_name
        current_model = ConfigManager.get_model_name()
        if current_model:
            self.model_input.setText(current_model)
        else:
            self.model_input.setText(ConfigManager.DEFAULT_MODEL_NAME)
        
        layout.addWidget(self.model_input)
        
        # Memori 数据库配置（可选）
        memori_label = QLabel("Memori 数据库 (可选，留空则使用本地 memori_databases/{小说名}.db):")
        layout.addWidget(memori_label)
        
        self.memori_db_input = QLineEdit()
        self.memori_db_input.setPlaceholderText("例如: mysql+pymysql://user:pass@127.0.0.1:3306/memori_{novel}")
        
        # 从配置文件加载当前 Memori 数据库 URL
        current_memori_url = ConfigManager.load_config().get("memori_database_url", "")
        if current_memori_url:
            self.memori_db_input.setText(current_memori_url)
        
        layout.addWidget(self.memori_db_input)
        
        # 提示信息
        tip_label = QLabel(
            "💡 提示：\n"
            "1) 支持任何兼容 OpenAI API 格式的服务，如 OpenAI、DeepSeek、Claude 等\n"
            "2) Memori 数据库连接可使用 {novel} 占位符，自动替换为小说名称，例如：\n"
            "   postgresql://user:pass@localhost/memori_{novel}"
        )
        tip_label.setStyleSheet("color: #2196F3; font-size: 11px; padding: 5px; background-color: #E3F2FD; border-radius: 3px;")
        layout.addWidget(tip_label)
        
        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self.save_config)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        
        self.setLayout(layout)
        self.is_password_mode = True
    
    def toggle_visibility(self):
        if self.is_password_mode:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.is_password_mode = False
        else:
            self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.is_password_mode = True
    
    def save_config(self):
        """保存所有配置"""
        api_key = self.api_key_input.text().strip()
        base_url = self.base_url_input.text().strip()
        model_name = self.model_input.text().strip()
        memori_db_url = self.memori_db_input.text().strip()
        
        if not api_key:
            QMessageBox.warning(self, "警告", "API Key 不能为空！")
            return
        
        if not base_url:
            QMessageBox.warning(self, "警告", "Base URL 不能为空！")
            return
        
        if not model_name:
            QMessageBox.warning(self, "警告", "Model Name 不能为空！")
            return
        
        # 保存所有配置到配置文件
        config = {
            'api_key': api_key,
            'base_url': base_url,
            'model_name': model_name
        }
        # Memori 数据库配置是可选项
        if memori_db_url:
            config['memori_database_url'] = memori_db_url
        
        if ConfigManager.save_config(config):
            # 同时更新环境变量
            os.environ["OPENAI_API_KEY"] = api_key
            QMessageBox.information(self, "成功", "API 配置已保存到配置文件！\n\nBase URL: " + base_url + "\nModel: " + model_name)
            self.accept()
        else:
            QMessageBox.critical(self, "错误", "保存配置失败，请检查文件权限！")
    
    def get_api_key(self):
        return self.api_key_input.text()


class NovelGeneratorWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AI 小说生成助手")
        self.setGeometry(100, 100, 1200, 800)
        
        # 存储小说数据
        self.novel_title = ""
        self.novel_desc = ""
        self.novel_channel = ""
        self.novel_type = ""
        self.novel_outline = ""
        self.character_setting = ""
        self.chapter_outline = ""
        
        # 章节大纲的卷数范围
        self.chapter_start_volume = ""
        self.chapter_end_volume = ""
        
        self.stream_worker = None
        
        # 创建UI
        self.init_ui()
    
    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout()
        central_widget.setLayout(main_layout)
        
        # 顶部标题
        title_label = QLabel("📚 AI 小说生成助手")
        title_label.setStyleSheet("font-size: 24px; font-weight: bold; padding: 15px; background-color: #4CAF50; color: white;")
        main_layout.addWidget(title_label)
        
        # 创建选项卡
        self.tab_widget = QTabWidget()
        
        # 选项卡1：基础设置
        self.tab_basic = self.create_basic_tab()
        self.tab_widget.addTab(self.tab_basic, "📝 基础设置")
        
        # 选项卡2：大纲生成
        self.tab_outline = self.create_outline_tab()
        self.tab_widget.addTab(self.tab_outline, "📋 小说大纲")
        
        # 选项卡3：人物设定
        self.tab_character = self.create_character_tab()
        self.tab_widget.addTab(self.tab_character, "👥 人物设定")
        
        # 选项卡4：章节大纲
        self.tab_chapter = self.create_chapter_tab()
        self.tab_widget.addTab(self.tab_chapter, "📖 章节大纲")
        
        # 选项卡5：章节写作
        self.tab_write = self.create_write_tab()
        self.tab_widget.addTab(self.tab_write, "✍️ 章节写作")
        
        main_layout.addWidget(self.tab_widget)
        
        # 底部按钮
        bottom_layout = QHBoxLayout()
        api_key_button = QPushButton("⚙ 设置 API")
        api_key_button.clicked.connect(self.open_api_key_dialog)
        api_key_button.setStyleSheet("background-color: #2196F3; color: white; padding: 8px;")
        
        # Memori 开关（如果可用）
        if MemoriManager.is_available():
            self.memori_checkbox = QCheckBox("🧠 记忆功能")
            self.memori_checkbox.setChecked(MemoriManager.is_enabled())
            self.memori_checkbox.stateChanged.connect(self.toggle_memori)
            self.memori_checkbox.setToolTip("启用后，AI 会根据之前生成的内容自动参考上下文")
            self.memori_checkbox.setStyleSheet("padding: 5px;")
            bottom_layout.addWidget(self.memori_checkbox)
        else:
            self.memori_checkbox = None
        
        # 测试 LLM 按钮
        test_llm_button = QPushButton("🧪 测试 LLM")
        test_llm_button.clicked.connect(self.test_llm_connection)
        test_llm_button.setStyleSheet("background-color: #8BC34A; color: white; padding: 8px;")
        bottom_layout.addWidget(test_llm_button)
        
        # 测试数据库按钮
        test_db_button = QPushButton("🗄️ 测试数据库")
        test_db_button.clicked.connect(self.test_database_connection)
        test_db_button.setStyleSheet("background-color: #795548; color: white; padding: 8px;")
        bottom_layout.addWidget(test_db_button)
        
        self.status_label = QLabel("就绪")
        self.status_label.setStyleSheet("color: gray; padding: 5px;")
        
        # 检查API key状态
        self.update_api_key_status()
        
        bottom_layout.addWidget(api_key_button)
        bottom_layout.addStretch()
        bottom_layout.addWidget(self.status_label)
        
        main_layout.addLayout(bottom_layout)
    
    def test_llm_connection(self):
        """测试 LLM 是否可用"""
        try:
            ok, msg = APIConfig.validate_config()
            if not ok:
                QMessageBox.warning(self, "LLM 测试", f"配置不完整：{msg}")
                return
            
            client = APIConfig.get_client()
            model = APIConfig.get_model_name()
            
            test_messages = [
                {"role": "system", "content": "你是一个测试助手。"},
                {"role": "user", "content": "请简要用一句话介绍一下你自己，用中文回答。"}
            ]
            
            resp = client.chat.completions.create(
                model=model,
                messages=test_messages,
                stream=False,
            )
            content = ""
            try:
                content = resp.choices[0].message.content or ""
            except Exception:
                content = str(resp)
            
            QMessageBox.information(
                self,
                "LLM 测试成功",
                f"模型：{model}\n\n返回内容（前100字）：\n{content[:100]}"
            )
        except Exception as e:
            QMessageBox.critical(
                self,
                "LLM 测试失败",
                f"调用 LLM 失败：\n{str(e)}"
            )
    
    def test_database_connection(self):
        """测试 Memori 数据库连接（用于 MySQL / PostgreSQL 等）"""
        # 需要安装 Memori 才有记忆数据库
        if not MemoriManager.is_available():
            QMessageBox.warning(
                self,
                "数据库测试",
                "未安装 Memori，记忆数据库功能不可用。\n\n"
                "如需使用请先执行：pip install memori"
            )
            return
        
        # 从配置中读取数据库 URL
        test_title = self.novel_title or "连接测试"
        db_url = ConfigManager.get_memori_database_url(test_title)
        
        if not db_url:
            QMessageBox.information(
                self,
                "数据库测试",
                "当前未在配置中设置 Memori 数据库连接。\n\n"
                "默认会使用本地 SQLite 文件，不需要额外测试。\n"
                "如需测试 MySQL，请在“⚙ 设置 API”中填写 Memori 数据库连接串。"
            )
            return
        
        # 尝试初始化 Memori，这一步会真实连接数据库并建表
        try:
            memori = MemoriManager.get_memori_for_novel(test_title)
            if memori is None:
                err = MemoriManager.get_last_error() or "未知错误"
                QMessageBox.critical(
                    self,
                    "数据库测试失败",
                    f"无法连接到数据库：\n{db_url}\n\n错误信息：\n{err}"
                )
            else:
                QMessageBox.information(
                    self,
                    "数据库测试成功",
                    f"已成功连接到数据库：\n{db_url}\n\n"
                    "Memori 初始化完成，可以安全使用记忆功能。"
                )
        except Exception as e:
            QMessageBox.critical(
                self,
                "数据库测试异常",
                f"测试过程中发生异常：\n{str(e)}"
            )
    
    def create_basic_tab(self):
        tab = QWidget()
        layout = QVBoxLayout()
        
        # 小说名称
        layout.addWidget(QLabel("小说名称："))
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("请输入小说名称")
        layout.addWidget(self.title_input)
        
        # 小说介绍
        layout.addWidget(QLabel("小说介绍："))
        self.desc_input = QTextEdit()
        self.desc_input.setPlaceholderText("请输入小说简介或故事背景...")
        self.desc_input.setMaximumHeight(150)
        layout.addWidget(self.desc_input)
        
        # 频道选择
        channel_layout = QHBoxLayout()
        channel_layout.addWidget(QLabel("小说频道："))
        self.channel_combo = QComboBox()
        self.channel_combo.addItems(["男频", "女频"])
        channel_layout.addWidget(self.channel_combo)
        channel_layout.addStretch()
        layout.addLayout(channel_layout)
        
        # 类型选择（多选下拉框）
        type_layout_row = QHBoxLayout()
        type_layout_row.addWidget(QLabel("小说类型（可多选）："))
        
        # 创建一个自定义的ComboBox样式，实际使用复选框列表
        self.type_combo = QComboBox()
        
        # 从文件加载类型列表
        self.load_novel_types()
        
        # 存储选中的类型
        self.selected_types = set()
        
        type_layout_row.addWidget(self.type_combo)
        
        # 添加管理类型按钮
        manage_type_btn = QPushButton("📝 管理类型")
        manage_type_btn.clicked.connect(self.open_type_manager)
        manage_type_btn.setStyleSheet("background-color: #FF9800; color: white; padding: 6px; font-weight: bold;")
        type_layout_row.addWidget(manage_type_btn)
        
        type_layout_row.addStretch()
        layout.addLayout(type_layout_row)
        
        # 提示标签显示已选择的类型
        self.type_selected_label = QLabel("未选择")
        self.type_selected_label.setStyleSheet("color: #666; font-size: 12px; padding: 5px;")
        layout.addWidget(self.type_selected_label)
        
        # 连接ComboBox的信号
        self.type_combo.activated.connect(self.on_type_combo_activated)
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        save_btn = QPushButton("✅ 保存基础信息")
        save_btn.clicked.connect(self.save_basic_info)
        save_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(save_btn)
        
        # 生成大纲按钮
        generate_outline_btn = QPushButton("🚀 生成小说大纲")
        generate_outline_btn.clicked.connect(self.generate_outline_from_basic)
        generate_outline_btn.setStyleSheet("background-color: #FF9800; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(generate_outline_btn)
        
        layout.addLayout(button_layout)
        
        layout.addStretch()
        tab.setLayout(layout)
        return tab
    
    def create_outline_tab(self):
        tab = QWidget()
        layout = QVBoxLayout()
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 生成按钮
        gen_btn = QPushButton("🚀 生成小说大纲")
        gen_btn.clicked.connect(self.generate_outline)
        gen_btn.setStyleSheet("background-color: #FF9800; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(gen_btn)
        
        # 保存按钮
        save_btn = QPushButton("💾 保存大纲")
        save_btn.clicked.connect(self.save_outline)
        save_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(save_btn)
        
        # 加载按钮
        load_btn = QPushButton("📂 加载大纲")
        load_btn.clicked.connect(self.load_outline)
        load_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(load_btn)
        
        button_layout.addStretch()
        layout.addLayout(button_layout)
        
        # 输出区域
        self.outline_output = QTextEdit()
        self.outline_output.setPlaceholderText("小说大纲将在这里显示...")
        layout.addWidget(self.outline_output)
        
        tab.setLayout(layout)
        return tab
    
    def create_character_tab(self):
        tab = QWidget()
        layout = QVBoxLayout()
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 生成按钮
        gen_btn = QPushButton("👥 生成人物设定")
        gen_btn.clicked.connect(self.generate_character)
        gen_btn.setStyleSheet("background-color: #9C27B0; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(gen_btn)
        
        # 保存按钮
        save_btn = QPushButton("💾 保存人物设定")
        save_btn.clicked.connect(self.save_character)
        save_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(save_btn)
        
        # 加载按钮
        load_btn = QPushButton("📂 加载人物设定")
        load_btn.clicked.connect(self.load_character)
        load_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(load_btn)
        
        button_layout.addStretch()
        layout.addLayout(button_layout)
        
        # 输出区域
        self.character_output = QTextEdit()
        self.character_output.setPlaceholderText("人物设定将在这里显示...")
        layout.addWidget(self.character_output)
        
        tab.setLayout(layout)
        return tab
    
    def create_chapter_tab(self):
        tab = QWidget()
        layout = QVBoxLayout()
        
        # 卷数选择区域
        range_layout = QHBoxLayout()
        range_layout.addWidget(QLabel("开始卷数："))
        self.start_volume_input = QLineEdit()
        self.start_volume_input.setPlaceholderText("例如：1")
        self.start_volume_input.setMaximumWidth(100)
        range_layout.addWidget(self.start_volume_input)
        
        range_layout.addWidget(QLabel("结束卷数："))
        self.end_volume_input = QLineEdit()
        self.end_volume_input.setPlaceholderText("例如：5")
        self.end_volume_input.setMaximumWidth(100)
        range_layout.addWidget(self.end_volume_input)
        
        range_layout.addStretch()
        layout.addLayout(range_layout)
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 生成按钮
        gen_btn = QPushButton("📚 生成章节大纲")
        gen_btn.clicked.connect(self.generate_chapter)
        gen_btn.setStyleSheet("background-color: #F44336; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(gen_btn)
        
        # 保存按钮
        save_btn = QPushButton("💾 保存章节大纲")
        save_btn.clicked.connect(self.save_chapter_outline)
        save_btn.setStyleSheet("background-color: #4CAF50; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(save_btn)
        
        # 加载按钮
        load_btn = QPushButton("📂 加载章节大纲")
        load_btn.clicked.connect(self.load_chapter_outline_file)
        load_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 10px; font-size: 14px;")
        button_layout.addWidget(load_btn)
        
        button_layout.addStretch()
        layout.addLayout(button_layout)
        
        # 输出区域
        self.chapter_output = QTextEdit()
        self.chapter_output.setPlaceholderText("章节大纲将在这里显示...")
        layout.addWidget(self.chapter_output)
        
        tab.setLayout(layout)
        return tab
    
    def create_write_tab(self):
        tab = QWidget()
        layout = QVBoxLayout()
        
        # 说明标签
        info_label = QLabel("请先生成章节大纲，然后点击下面的按钮来开始章节写作")
        info_label.setStyleSheet("color: #666; padding: 5px;")
        layout.addWidget(info_label)
        
        # 按钮布局
        button_layout = QHBoxLayout()
        
        # 加载章节大纲按钮
        load_btn = QPushButton("📄 加载章节大纲")
        load_btn.clicked.connect(self.load_chapter_outline)
        load_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 8px;")
        button_layout.addWidget(load_btn)
        
        button_layout.addStretch()
        layout.addLayout(button_layout)
        
        # 创建一个滚动区域来显示章节列表
        scroll = QScrollArea()
        scroll_widget = QWidget()
        self.write_layout = QVBoxLayout()
        scroll_widget.setLayout(self.write_layout)
        scroll.setWidget(scroll_widget)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        
        tab.setLayout(layout)
        return tab
    
    def open_api_key_dialog(self):
        dialog = ApiKeyDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # 更新API key状态显示
            self.update_api_key_status()
    
    def update_api_key_status(self):
        """更新API配置状态显示"""
        api_key = ConfigManager.get_api_key()
        base_url = ConfigManager.get_base_url()
        model_name = ConfigManager.get_model_name()
        
        if api_key:
            # 显示简化的base_url（只显示域名部分）
            try:
                from urllib.parse import urlparse
                parsed = urlparse(base_url)
                short_url = parsed.netloc or base_url[:30]
            except:
                short_url = base_url[:30]
            
            memori_status = ""
            if MemoriManager.is_available():
                if MemoriManager.is_enabled():
                    memori_status = " | 🧠记忆:开启"
                else:
                    memori_status = " | 🧠记忆:关闭"
            
            self.status_label.setText(f"✅ API已配置 | {short_url} | {model_name}{memori_status}")
            self.status_label.setStyleSheet("color: green; padding: 5px;")
        else:
            self.status_label.setText("⚠️ API 未配置，请点击设置按钮配置")
            self.status_label.setStyleSheet("color: orange; padding: 5px;")
    
    def toggle_memori(self, state):
        """切换 Memori 功能"""
        enabled = (state == Qt.CheckState.Checked.value)
        MemoriManager.set_enabled(enabled)
        self.update_api_key_status()
        
        if enabled:
            if self.novel_title:
                # 为当前小说初始化 Memori
                MemoriManager.get_memori_for_novel(self.novel_title)
            QMessageBox.information(self, "记忆功能", "记忆功能已启用！\n\nAI 将根据之前生成的内容自动参考上下文，使章节之间更加连贯。")
        else:
            QMessageBox.information(self, "记忆功能", "记忆功能已关闭。")
    
    def load_novel_types(self):
        """从文件加载小说类型列表"""
        default_types = ["爽文", "修真", "穿越", "都市", "玄幻", "仙侠", "历史", "科幻", "言情", "悬疑"]
        
        try:
            if os.path.exists("novel_types.txt"):
                with open("novel_types.txt", 'r', encoding='utf-8') as f:
                    types = [line.strip() for line in f.readlines() if line.strip()]
                if types:
                    # 使用文件中的类型
                    for item in types:
                        self.type_combo.addItem(item)
                else:
                    # 如果文件为空，使用默认类型并保存
                    for item in default_types:
                        self.type_combo.addItem(item)
                    with open("novel_types.txt", 'w', encoding='utf-8') as f:
                        for item in default_types:
                            f.write(item + '\n')
            else:
                # 文件不存在，使用默认类型并创建文件
                for item in default_types:
                    self.type_combo.addItem(item)
                with open("novel_types.txt", 'w', encoding='utf-8') as f:
                    for item in default_types:
                        f.write(item + '\n')
        except Exception as e:
            print(f"加载类型列表失败: {e}")
            # 出错时使用默认类型
            for item in default_types:
                self.type_combo.addItem(item)
    
    def open_type_manager(self):
        """打开类型管理对话框"""
        dialog = NovelTypeDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # 重新加载类型列表
            self.type_combo.clear()
            self.load_novel_types()
            QMessageBox.information(self, "成功", "类型列表已更新！")
    
    def on_type_combo_activated(self, index):
        """处理类型选择"""
        selected_text = self.type_combo.itemText(index)
        if selected_text in self.selected_types:
            # 如果已选择，则取消选择
            self.selected_types.remove(selected_text)
        else:
            # 如果未选择，则添加
            self.selected_types.add(selected_text)
        
        # 更新显示的标签
        if self.selected_types:
            types_str = "、".join(sorted(self.selected_types))
            self.type_selected_label.setText(f"已选择：{types_str}")
        else:
            self.type_selected_label.setText("未选择")
    
    def save_basic_info(self):
        self.novel_title = self.title_input.text().strip()
        self.novel_desc = self.desc_input.toPlainText().strip()
        self.novel_channel = self.channel_combo.currentText()
        
        # 获取多选的类型（从set中获取）
        self.novel_type = "、".join(sorted(self.selected_types))
        
        if not self.novel_title:
            QMessageBox.warning(self, "警告", "请输入小说名称！")
            return
        
        if not self.novel_desc:
            QMessageBox.warning(self, "警告", "请输入小说介绍！")
            return
        
        if not self.novel_type:
            QMessageBox.warning(self, "警告", "请至少选择一种小说类型！")
            return
        
        # 如果 Memori 启用，为这本小说初始化 Memori
        if MemoriManager.is_enabled() and self.novel_title:
            MemoriManager.get_memori_for_novel(self.novel_title)
        
        # 显示保存成功并提示下一步
        reply = QMessageBox.question(
            self, 
            "保存成功", 
            "基础信息已保存！\n\n现在可以切换到小说大纲选项卡，点击生成小说大纲按钮开始生成。",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Yes
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            # 自动切换到小说大纲选项卡
            self.tab_widget.setCurrentIndex(1)
    
    def generate_outline_from_basic(self):
        """从基础设置页面直接生成大纲"""
        self.save_basic_info()
        
        if not self.novel_title or not self.novel_desc:
            return
        
        # 切换到小说大纲选项卡
        self.tab_widget.setCurrentIndex(1)
        
        # 调用生成大纲方法
        self.generate_outline()
    
    def generate_outline(self):
        if not self.novel_title or not self.novel_desc:
            QMessageBox.warning(self, "警告", "请先填写并保存基础信息！")
            return
        
        if not ConfigManager.get_api_key():
            QMessageBox.warning(self, "配置错误", "请设置 API Key")
            return
        
        self.status_label.setText("正在生成大纲...")
        
        prompt = f"""请你帮我写一本小说，需求如下：
小说名称：{self.novel_title}
小说介绍：{self.novel_desc}
小说频道：{self.novel_channel}
小说类型：{self.novel_type}

帮我按照以上提示词，帮我写一本小说100万字，小说分为10大卷，帮我生成一个大纲，并展示出这10卷的大纲，以及每卷大纲的故事情节。"""
        
        messages = [
            {"role": "system", "content": "你是一个专业的小说创作助手，擅长创作各种类型的小说。"},
            {"role": "user", "content": prompt}
        ]
        
        self.outline_output.clear()
        self.outline_output.append("正在生成大纲，请稍候...\n\n")
        
        self.stream_worker = StreamWorker(messages, novel_title=self.novel_title)
        self.stream_worker.text_chunk.connect(lambda chunk: self.outline_output.insertPlainText(chunk))
        self.stream_worker.error_signal.connect(lambda msg: QMessageBox.critical(self, "生成错误", msg))
        self.stream_worker.finished_signal.connect(lambda content: (
            setattr(self, 'novel_outline', content),
            self.status_label.setText("大纲生成完成！"),
            self.tab_widget.setTabEnabled(1, True)
        ))
        self.stream_worker.start()
    
    def save_outline(self):
        """保存小说大纲到文件"""
        if not self.novel_outline:
            QMessageBox.warning(self, "警告", "没有可保存的大纲内容！")
            return
        
        # 打开文件保存对话框
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存小说大纲",
            f"{self.novel_title}_大纲.txt" if self.novel_title else "小说大纲.txt",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(f"小说名称：{self.novel_title}\n\n")
                    f.write(f"小说介绍：{self.novel_desc}\n\n")
                    f.write(f"小说频道：{self.novel_channel}\n\n")
                    f.write(f"小说类型：{self.novel_type}\n\n")
                    f.write("="*50 + "\n\n")
                    f.write("小说大纲：\n\n")
                    f.write(self.novel_outline)
                QMessageBox.information(self, "成功", f"大纲已保存到：\n{file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"保存失败：{str(e)}")
    
    def load_outline(self):
        """从文件加载小说大纲"""
        # 打开文件选择对话框
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "加载小说大纲",
            "",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                # 解析内容，提取大纲部分
                lines = content.split('\n')
                outline_start = False
                outline_content = []
                title_info = {}
                
                for line in lines:
                    if line.startswith('小说名称：'):
                        title_info['title'] = line.replace('小说名称：', '').strip()
                    elif line.startswith('小说介绍：'):
                        title_info['desc'] = line.replace('小说介绍：', '').strip()
                    elif line.startswith('小说频道：'):
                        title_info['channel'] = line.replace('小说频道：', '').strip()
                    elif line.startswith('小说类型：'):
                        title_info['type'] = line.replace('小说类型：', '').strip()
                    elif line.startswith('小说大纲：') or line.strip() == '='*50:
                        outline_start = True
                        continue
                    
                    if outline_start and line.strip():
                        outline_content.append(line)
                
                # 更新大纲内容和基础信息
                loaded_outline = '\n'.join(outline_content)
                if loaded_outline:
                    self.novel_outline = loaded_outline
                    self.outline_output.setPlainText(loaded_outline)
                    
                    # 更新基础信息
                    if title_info.get('title'):
                        self.novel_title = title_info['title']
                        self.title_input.setText(title_info['title'])
                    if title_info.get('desc'):
                        self.novel_desc = title_info['desc']
                        self.desc_input.setPlainText(title_info['desc'])
                    if title_info.get('channel'):
                        # 找到匹配的频道
                        index = self.channel_combo.findText(title_info['channel'])
                        if index >= 0:
                            self.channel_combo.setCurrentIndex(index)
                    if title_info.get('type'):
                        # 恢复多选类型（通过顿号分隔）
                        type_names = title_info['type'].split('、')
                        self.selected_types = set(type_names)
                        # 更新显示
                        if self.selected_types:
                            types_str = "、".join(sorted(self.selected_types))
                            self.type_selected_label.setText(f"已选择：{types_str}")
                        else:
                            self.type_selected_label.setText("未选择")
                    
                    QMessageBox.information(self, "成功", f"大纲已加载：\n{file_path}")
                else:
                    QMessageBox.warning(self, "警告", "文件中没有找到有效的提纲内容！")
                    
            except Exception as e:
                QMessageBox.critical(self, "错误", f"加载失败：{str(e)}")
    
    def generate_character(self):
        if not self.novel_outline:
            QMessageBox.warning(self, "警告", "请先生成小说大纲！")
            return
        
        if not ConfigManager.get_api_key():
            QMessageBox.warning(self, "配置错误", "请设置 API Key")
            return
        
        self.status_label.setText("正在生成人物设定...")
        
        prompt = f"""结合以上每卷的卷名和每一卷的故事情节，帮我设计出故事出场人物和主要人物背景设定，按照每一卷和故事发展顺序以文字的形式输出，人物性格鲜明。

故事大纲：
{self.novel_outline[:2000]}"""  # 只取前2000字
        
        messages = [
            {"role": "system", "content": "你是一个专业的小说创作助手，擅长设计小说人物。"},
            {"role": "user", "content": prompt}
        ]
        
        self.character_output.clear()
        self.character_output.append("正在生成人物设定，请稍候...\n\n")
        
        self.stream_worker = StreamWorker(messages, novel_title=self.novel_title)
        self.stream_worker.text_chunk.connect(lambda chunk: self.character_output.insertPlainText(chunk))
        self.stream_worker.error_signal.connect(lambda msg: QMessageBox.critical(self, "生成错误", msg))
        self.stream_worker.finished_signal.connect(lambda content: (
            setattr(self, 'character_setting', content),
            self.status_label.setText("人物设定生成完成！"),
            self.tab_widget.setTabEnabled(2, True)
        ))
        self.stream_worker.start()
    
    def save_character(self):
        """保存人物设定到文件"""
        if not self.character_setting:
            QMessageBox.warning(self, "警告", "没有可保存的人物设定内容！")
            return
        
        # 打开文件保存对话框
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存人物设定",
            f"{self.novel_title}_人物设定.txt" if self.novel_title else "人物设定.txt",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(f"小说名称：{self.novel_title}\n\n")
                    f.write("="*50 + "\n\n")
                    f.write("人物设定：\n\n")
                    f.write(self.character_setting)
                QMessageBox.information(self, "成功", f"人物设定已保存到：\n{file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"保存失败：{str(e)}")
    
    def load_character(self):
        """从文件加载人物设定"""
        # 打开文件选择对话框
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "加载人物设定",
            "",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                # 解析内容，提取人物设定部分
                lines = content.split('\n')
                character_start = False
                character_content = []
                
                for line in lines:
                    if line.startswith('人物设定：') or line.strip() == '='*50:
                        character_start = True
                        continue
                    
                    if character_start and line.strip():
                        character_content.append(line)
                
                # 更新人物设定内容
                loaded_character = '\n'.join(character_content)
                if loaded_character:
                    self.character_setting = loaded_character
                    self.character_output.setPlainText(loaded_character)
                    QMessageBox.information(self, "成功", f"人物设定已加载：\n{file_path}")
                else:
                    QMessageBox.warning(self, "警告", "文件中没有找到有效的人物设定内容！")
                    
            except Exception as e:
                QMessageBox.critical(self, "错误", f"加载失败：{str(e)}")
    
    def generate_chapter(self):
        if not self.character_setting:
            QMessageBox.warning(self, "警告", "请先生成人物设定！")
            return
        
        if not ConfigManager.get_api_key():
            QMessageBox.warning(self, "配置错误", "请设置 API Key")
            return
        
        # 获取卷数范围
        start_volume_str = self.start_volume_input.text().strip()
        end_volume_str = self.end_volume_input.text().strip()
        
        if not start_volume_str or not end_volume_str:
            QMessageBox.warning(self, "警告", "请输入开始卷数和结束卷数！")
            return
        
        try:
            start_volume = int(start_volume_str)
            end_volume = int(end_volume_str)
            
            if start_volume < 1 or end_volume < 1:
                QMessageBox.warning(self, "警告", "卷数必须大于0！")
                return
            
            if start_volume > end_volume:
                QMessageBox.warning(self, "警告", "开始卷数不能大于结束卷数！")
                return
            
            if end_volume > 10:
                QMessageBox.warning(self, "警告", "结束卷数不能大于10（总共有10卷）！")
                return
                
        except ValueError:
            QMessageBox.warning(self, "警告", "请输入有效的数字！")
            return
        
        self.status_label.setText(f"正在生成第{start_volume}卷到第{end_volume}卷的章节大纲...")
        
        # 提取指定范围的小说大纲
        outline_parts = []
        lines = self.novel_outline.split('\n')
        current_volume = 0
        in_range = False
        
        for line in lines:
            # 检查是否是卷标题（例如："第一卷"、"第一卷："等）
            if '第' in line and ('卷' in line) and any(char.isdigit() for char in line):
                # 提取卷号
                match = re.search(r'第(\d+)卷', line)
                if match:
                    current_volume = int(match.group(1))
                    in_range = start_volume <= current_volume <= end_volume
            
            if in_range:
                outline_parts.append(line)
        
        range_outline = '\n'.join(outline_parts)
        if not range_outline:
            range_outline = self.novel_outline[:1500]  # 如果提取失败，使用前1500字
        
        prompt = f"""按照以上人物设定，将这100万字的小说中第{start_volume}卷到第{end_volume}卷，将每一卷分为20章，按照顺序输出成每一卷的卷名和每一章的章名，并附上每一章的故事发展情节。

人物设定：
{self.character_setting[:1500]}

相关卷的大纲：
{range_outline[:2000]}"""  # 只取相关部分
        
        messages = [
            {"role": "system", "content": "你是一个专业的小说创作助手，擅长规划小说章节结构。"},
            {"role": "user", "content": prompt}
        ]
        
        self.chapter_output.clear()
        self.chapter_output.append(f"正在生成第{start_volume}卷到第{end_volume}卷的章节大纲，请稍候...\n\n")
        
        # 保存卷数范围
        self.chapter_start_volume = str(start_volume)
        self.chapter_end_volume = str(end_volume)
        
        self.stream_worker = StreamWorker(messages, novel_title=self.novel_title)
        self.stream_worker.text_chunk.connect(lambda chunk: self.chapter_output.insertPlainText(chunk))
        self.stream_worker.error_signal.connect(lambda msg: QMessageBox.critical(self, "生成错误", msg))
        self.stream_worker.finished_signal.connect(lambda content: (
            setattr(self, 'chapter_outline', content),
            self.status_label.setText(f"第{start_volume}-{end_volume}卷章节大纲生成完成！")
        ))
        self.stream_worker.start()
    
    def save_chapter_outline(self):
        """保存章节大纲到文件"""
        if not self.chapter_outline:
            QMessageBox.warning(self, "警告", "没有可保存的章节大纲内容！")
            return
        
        # 构建文件名，包含卷范围
        if self.novel_title:
            if self.chapter_start_volume and self.chapter_end_volume:
                default_filename = f"{self.novel_title}_章节大纲_第{self.chapter_start_volume}-{self.chapter_end_volume}卷.txt"
            else:
                default_filename = f"{self.novel_title}_章节大纲.txt"
        else:
            if self.chapter_start_volume and self.chapter_end_volume:
                default_filename = f"章节大纲_第{self.chapter_start_volume}-{self.chapter_end_volume}卷.txt"
            else:
                default_filename = "章节大纲.txt"
        
        # 打开文件保存对话框
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存章节大纲",
            default_filename,
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write(f"小说名称：{self.novel_title}\n\n")
                    f.write("="*50 + "\n\n")
                    f.write("章节大纲：\n\n")
                    f.write(self.chapter_outline)
                QMessageBox.information(self, "成功", f"章节大纲已保存到：\n{file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"保存失败：{str(e)}")
    
    def load_chapter_outline_file(self):
        """从文件加载章节大纲"""
        # 打开文件选择对话框
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "加载章节大纲",
            "",
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                # 解析内容，提取章节大纲部分
                lines = content.split('\n')
                chapter_start = False
                chapter_content = []
                
                for line in lines:
                    if line.startswith('章节大纲：') or line.strip() == '='*50:
                        chapter_start = True
                        continue
                    
                    if chapter_start and line.strip():
                        chapter_content.append(line)
                
                # 更新章节大纲内容
                loaded_chapter = '\n'.join(chapter_content)
                if loaded_chapter:
                    self.chapter_outline = loaded_chapter
                    self.chapter_output.setPlainText(loaded_chapter)
                    QMessageBox.information(self, "成功", f"章节大纲已加载：\n{file_path}")
                else:
                    QMessageBox.warning(self, "警告", "文件中没有找到有效的章节大纲内容！")
                    
            except Exception as e:
                QMessageBox.critical(self, "错误", f"加载失败：{str(e)}")
    
    def load_chapter_outline(self):
        """加载章节大纲到写作界面"""
        if not self.chapter_outline:
            QMessageBox.warning(self, "警告", "请先生成章节大纲！")
            return
        
        # 清空现有的布局
        while self.write_layout.count():
            child = self.write_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        
        # 解析章节大纲，按卷和章节组织
        chapters_data = self._parse_chapter_outline(self.chapter_outline)
        
        # 创建UI组件展示
        for vol_info in chapters_data:
            # 创建卷的容器
            vol_group = QWidget()
            vol_layout = QVBoxLayout()
            vol_group.setLayout(vol_layout)
            
            # 卷标题
            vol_title = QLabel(vol_info['volume_title'])
            vol_title.setStyleSheet("font-size: 16px; font-weight: bold; background-color: #E3F2FD; padding: 10px;")
            vol_layout.addWidget(vol_title)
            
            # 为每章创建编辑区域
            for idx, chapter in enumerate(vol_info['chapters']):
                chapter_widget = QWidget()
                chapter_layout = QVBoxLayout()
                chapter_widget.setLayout(chapter_layout)
                
                # 章节标题
                chapter_title = QLabel(chapter['title'])
                chapter_title.setStyleSheet("font-size: 14px; font-weight: bold; background-color: #F5F5F5; padding: 5px;")
                chapter_layout.addWidget(chapter_title)
                
                # 章节细节描述（可编辑）
                detail_edit = QTextEdit()
                detail_edit.setPlainText(chapter['detail'])
                detail_edit.setMaximumHeight(80)
                detail_edit.setPlaceholderText("编辑章节细节...")
                chapter_layout.addWidget(detail_edit)
                
                # 输出区域（先创建，才能在按钮中使用）
                output = QTextEdit()
                output.setPlaceholderText("生成的内容将显示在这里...")
                output.setMaximumHeight(200)
                output.setReadOnly(True)
                chapter_layout.addWidget(output)
                
                # 按钮布局
                button_layout = QHBoxLayout()
                button_layout.setSpacing(10)  # 设置按钮之间的间距
                
                # 获取上一章和下一章信息
                prev_chapter = vol_info['chapters'][idx - 1] if idx > 0 else None
                next_chapter = vol_info['chapters'][idx + 1] if idx < len(vol_info['chapters']) - 1 else None
                
                # 生成按钮
                gen_btn = QPushButton("✍️ 生成")
                # 创建闭包来捕获所有需要的变量
                def make_generate_handler(vol, ch, detail_edit_obj, out_widget, prev_ch, next_ch, prev_output_widget):
                    def handler():
                        try:
                            # 获取上一章的完整内容（如果有）
                            prev_content = ""
                            if prev_output_widget:
                                prev_content = prev_output_widget.toPlainText().strip()
                                # 清理掉"生成完成"等提示信息
                                if "✅ 文章生成完成！" in prev_content:
                                    prev_content = prev_content.replace("✅ 文章生成完成！", "").strip()
                            
                            # 将上一章内容添加到上一章信息中
                            if prev_ch and prev_content:
                                prev_ch['generated_content'] = prev_content
                            
                            self.generate_chapter_content(vol, ch, detail_edit_obj.toPlainText(), out_widget, prev_ch, next_ch)
                        except Exception as e:
                            QMessageBox.critical(self, "错误", f"生成失败：{str(e)}")
                    return handler
                
                # 获取上一章的输出组件（如果存在）
                prev_output = vol_info['chapters'][idx - 1]['output_widget'] if idx > 0 and 'output_widget' in vol_info['chapters'][idx - 1] else None
                
                gen_btn.clicked.connect(make_generate_handler(
                    vol_info['volume_title'], 
                    chapter['title'], 
                    detail_edit, 
                    output, 
                    prev_chapter, 
                    next_chapter,
                    prev_output  # 传入上一章的输出组件
                ))
                gen_btn.setFixedWidth(120)
                gen_btn.setStyleSheet("background-color: #2196F3; color: white; padding: 8px; font-weight: bold; border: 2px solid #1976D2; border-radius: 5px;")
                button_layout.addWidget(gen_btn)
                
                # 保存按钮
                save_btn = QPushButton("💾 保存")
                save_btn.clicked.connect(lambda checked, vol=vol_info['volume_title'], 
                                         ch=chapter['title'], out=output: 
                                         self.save_chapter_content(vol, ch, out.toPlainText()))
                save_btn.setFixedWidth(120)
                save_btn.setStyleSheet("background-color: #FFD700; color: #000000; padding: 8px; font-weight: bold; border: 3px solid #FFA500; border-radius: 6px;")
                button_layout.addWidget(save_btn)
                
                # 查看文章按钮
                view_btn = QPushButton("👁 查看")
                view_btn.clicked.connect(lambda checked, vol=vol_info['volume_title'], 
                                        ch=chapter['title'], out=output: 
                                        self.view_chapter_article(vol, ch, out.toPlainText(), out))
                view_btn.setFixedWidth(120)
                view_btn.setStyleSheet("background-color: #9C27B0; color: white; padding: 8px; font-weight: bold; border: 2px solid #7B1FA2; border-radius: 5px;")
                button_layout.addWidget(view_btn)
                
                # 添加弹性空间，使按钮靠左对齐
                button_layout.addStretch()
                
                chapter_layout.addLayout(button_layout)
                
                # 保存输出区域的引用
                chapter['output_widget'] = output
                
                vol_layout.addWidget(chapter_widget)
            
            self.write_layout.addWidget(vol_group)
    
    def _parse_chapter_outline(self, outline_text):
        """解析章节大纲文本，返回结构化数据"""
        chapters_data = []
        lines = outline_text.split('\n')
        
        current_volume = None
        current_chapter = None
        
        for line in lines:
            line = line.strip()
            if not line:
                continue
            
            # 检测卷标题
            volume_match = re.search(r'第[一二三四五六七八九十\d]+卷[：:]*\s*(.*)', line)
            if volume_match:
                if current_volume is not None:
                    chapters_data.append(current_volume)
                current_volume = {
                    'volume_title': line,
                    'chapters': []
                }
                current_chapter = None
                continue
            
            # 检测章标题
            chapter_match = re.search(r'第[一二三四五六七八九十\d]+章[：:]*\s*(.*)', line)
            if chapter_match:
                if current_chapter is not None and current_volume is not None:
                    current_volume['chapters'].append(current_chapter)
                if current_volume is not None:
                    current_chapter = {
                        'title': line,
                        'detail': ''
                    }
                continue
            
            # 如果是细节内容
            if current_chapter is not None and current_volume is not None and line:
                current_chapter['detail'] += line + '\n'
        
        # 添加最后一个章节和卷
        if current_chapter is not None and current_volume is not None:
            current_volume['chapters'].append(current_chapter)
        if current_volume is not None:
            chapters_data.append(current_volume)
        
        # 如果没有解析到结构化数据，至少创建一个基本结构
        if not chapters_data:
            # 简单分段处理
            chapters_data = [{
                'volume_title': '第一卷',
                'chapters': [{
                    'title': '第一章',
                    'detail': outline_text[:500]
                }]
            }]
        
        return chapters_data
    
    def generate_chapter_content(self, volume_title, chapter_title, chapter_detail, output_widget, prev_chapter=None, next_chapter=None):
        """生成指定章节的内容"""
        print(f"DEBUG: generate_chapter_content 被调用")
        print(f"DEBUG: volume_title={volume_title}, chapter_title={chapter_title}")
        print(f"DEBUG: output_widget type = {type(output_widget)}")
        
        if not ConfigManager.get_api_key():
            QMessageBox.warning(self, "配置错误", "请设置 API Key")
            return
        
        self.status_label.setText(f"正在生成 {volume_title} {chapter_title}...")
        print(f"DEBUG: API Key 已设置，开始生成")
        
        # 清理之前的 worker（如果存在）
        if hasattr(self, 'chapter_worker') and self.chapter_worker and self.chapter_worker.isRunning():
            print("DEBUG: 停止之前的 worker")
            self.chapter_worker.quit()
            self.chapter_worker.wait()
        
        # 清空输出区域
        output_widget.clear()
        output_widget.append("⏳ 文章正在生成中，请耐心等待...\n\n")
        
        # 显示"正在生成"弹窗
        self.progress_dialog = QProgressDialog("文章正在生成中，请耐心等待...", None, 0, 0, self)
        self.progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress_dialog.setCancelButton(None)  # 不显示取消按钮
        self.progress_dialog.show()
        
        # 构建上下文信息
        context_info = ""
        
        if prev_chapter:
            # 优先使用上一章的完整生成内容
            prev_content = prev_chapter.get('generated_content', '')
            if prev_content:
                # 只取上一章内容的末尾2000字，避免过长
                prev_content_short = prev_content[-2000:] if len(prev_content) > 2000 else prev_content
                context_info += f"""
上一章信息：
- 上一章标题：{prev_chapter.get('title', '无')}
- 上一章完整内容（末尾部分）：
{prev_content_short}

"""
            else:
                # 如果没有生成内容，则使用大纲信息
                context_info += f"""
上一章信息：
- 上一章标题：{prev_chapter.get('title', '无')}
- 上一章情节：{prev_chapter.get('detail', '无')[:300]}

"""
        
        if next_chapter:
            context_info += f"""
下一章信息：
- 下一章标题：{next_chapter.get('title', '无')}
- 下一章情节：{next_chapter.get('detail', '无')[:300]}

"""
        
        prompt = f"""请基于以下信息，为一本小说创作完整的一章内容。

小说信息：
- 小说名称：{self.novel_title}
- 小说类型：{self.novel_type}
- 小说频道：{self.novel_channel}

{context_info}
当前章节信息：
- 卷名：{volume_title}
- 章节名：{chapter_title}
- 章节细节：{chapter_detail}

**重要要求：**
1. **字数要求**：严格控制在6500-8500字之间
2. **完整性**：必须在限定字数内完成这一章的全部情节，给出明确的结尾，绝不能中途截断
3. **节奏控制**：合理安排情节展开速度，确保在达到最低字数6500字前完成所有关键情节并给出自然结尾
4. **情节要求**：
   - 情节紧凑，引人入胜
   - 符合小说类型和频道特点
   - 语言流畅，描写生动
   - 与章节大纲相符
5. **连贯性**：
   - 与上一章情节连贯（如果有上一章）
   - 为下一章做好自然铺垫（如果有下一章）

**创作要点：**请特别注意控制节奏和字数，优先确保在6500-8500字之间完成完整章节。
"""
        
        messages = [
            {"role": "system", "content": "你是一个专业的小说创作助手，擅长创作各种类型的小说章节内容。"},
            {"role": "user", "content": prompt}
        ]
        
        # 创建一个新的StreamWorker来生成内容（传入小说名称以使用 Memori）
        worker = StreamWorker(messages, novel_title=self.novel_title)
        self.chapter_worker = worker  # 保存引用
        
        # 直接更新输出区域
        def on_chunk(chunk):
            try:
                # 如果是第一个chunk，先清除"正在生成中"的提示
                current_text = output_widget.toPlainText()
                if current_text.startswith("⏳ 文章正在生成中，请耐心等待..."):
                    output_widget.clear()
                output_widget.insertPlainText(chunk)
            except Exception as e:
                print(f"DEBUG: on_chunk 错误: {str(e)}")
        
        def on_finish(content):
            try:
                # 关闭"正在生成"弹窗
                if hasattr(self, 'progress_dialog') and self.progress_dialog:
                    self.progress_dialog.close()
                    self.progress_dialog = None
                
                # 添加生成完成的提示
                output_widget.append("\n\n✅ 文章生成完成！")
                self.status_label.setText(f"✅ {volume_title} {chapter_title} 生成完成！")
                print(f"DEBUG: 章节生成完成，内容长度: {len(content)}")
                # 显示完成提示框
                QMessageBox.information(self, "✅ 生成完成", f"章节《{chapter_title}》的内容已生成完成！\n\n共生成 {len(content)} 字")
            except Exception as e:
                print(f"DEBUG: on_finish 错误: {str(e)}")
        
        def on_error(error_msg):
            try:
                # 关闭"正在生成"弹窗
                if hasattr(self, 'progress_dialog') and self.progress_dialog:
                    self.progress_dialog.close()
                    self.progress_dialog = None
                
                QMessageBox.critical(self, "生成错误", f"生成章节内容时出错：\n{error_msg}")
                output_widget.append(f"\n\n生成失败：{error_msg}")
            except Exception as e:
                print(f"DEBUG: on_error 错误: {str(e)}")
        
        try:
            worker.text_chunk.connect(on_chunk)
            worker.error_signal.connect(on_error)
            worker.finished_signal.connect(on_finish)
            print("DEBUG: 准备启动 worker")
            worker.start()
            print("DEBUG: worker 已启动")
        except Exception as e:
            print(f"DEBUG: 启动 worker 时出错: {str(e)}")
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "启动错误", f"启动生成线程时出错：\n{str(e)}")
    
    def view_chapter_article(self, volume_title, chapter_title, content, output_widget=None):
        """查看文章（带编辑功能）"""
        # 检查是否有内容
        if not content or content.strip() == "" or "正在生成" in content or "⏳" in content:
            QMessageBox.warning(self, "警告", "请先生成章节内容！")
            return
        
        # 打开查看文章对话框
        dialog = ArticleViewDialog(volume_title, chapter_title, content, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # 如果用户保存了修改，更新输出区域
            modified_content = dialog.get_content()
            if output_widget and modified_content != content:
                # 如果传入了output_widget且内容有修改，则更新它
                output_widget.clear()
                output_widget.setPlainText(modified_content)
                output_widget.append("\n\n✅ 文章已更新！")
    
    def save_chapter_content(self, volume_title, chapter_title, content):
        """保存章节内容到文件"""
        # 只要内容不为空就可以保存
        if not content or content.strip() == "":
            QMessageBox.warning(self, "警告", "没有可保存的内容！请先生成章节内容。")
            return
        
        # 构建默认文件名
        if self.novel_title:
            default_filename = f"{self.novel_title}_{volume_title}_{chapter_title}.txt"
        else:
            default_filename = f"{volume_title}_{chapter_title}.txt"
        
        # 清理文件名中的非法字符
        import re
        default_filename = re.sub(r'[<>:"/\\|?*]', '_', default_filename)
        
        # 打开文件保存对话框
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "保存章节内容",
            default_filename,
            "文本文件 (*.txt);;所有文件 (*.*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'w', encoding='utf-8') as f:
                    # 写入文件头
                    f.write(f"小说名称：{self.novel_title}\n\n")
                    f.write(f"卷名：{volume_title}\n")
                    f.write(f"章节名：{chapter_title}\n")
                    f.write("="*50 + "\n\n")
                    f.write("章节内容：\n\n")
                    # 写入章节内容
                    f.write(content)
                QMessageBox.information(self, "成功", f"章节内容已保存到：\n{file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"保存失败：{str(e)}")


def main():
    app = QApplication(sys.argv)
    
    # 程序启动时自动加载配置文件中的API配置
    api_key = ConfigManager.get_api_key()
    base_url = ConfigManager.get_base_url()
    model_name = ConfigManager.get_model_name()
    
    if api_key:
        print(f"已从配置文件加载API配置:")
        print(f"  - API Key: {api_key[:10]}... (长度: {len(api_key)})")
        print(f"  - Base URL: {base_url}")
        print(f"  - Model: {model_name}")
        os.environ["OPENAI_API_KEY"] = api_key
    else:
        print("未找到保存的API配置，请在设置中配置")
        print(f"默认配置: Base URL={ConfigManager.DEFAULT_BASE_URL}, Model={ConfigManager.DEFAULT_MODEL_NAME}")
    
    window = NovelGeneratorWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
