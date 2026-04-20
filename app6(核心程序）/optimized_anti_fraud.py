"""
智能反诈助手 - 精简优化版
功能：
1. 三种用户身份（儿童、成人、老年人）
2. 多模态支持（图像+文本+音频）
3. 话题边界检测（自动判断是否与反诈相关）
4. 诈骗风险优先输出简明理由和阻止话术
5. 可独立运行，不依赖其他项目文件
"""
import os

from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, List
import requests
import json
import re
import time
import uvicorn
from contextlib import asynccontextmanager
import base64
import io

# ==================== 配置 ====================

# API 配置
API_CONFIG = {
    # 优先从环境变量读取 API 密钥，若未设置则使用代码中的占位值（建议从不在版本库中保留真实密钥）
    "api_key": os.getenv("DASHSCOPE_API_KEY", "sk-01da65b9b26949c282b5b3cada228b51"),  # 阿里云百炼 API 密钥
    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",  # 阿里云 DashScope 兼容地址
    "model": "qwen-omni-turbo"  # 通义千问全模态大模型（图像+文本+音频）
}

# 应用配置
APP_CONFIG = {
    "title": "智能反诈助手 API - 精简优化版",
    "description": "面向三类核心人群的防诈骗AI助手，优先输出简明理由和阻止话术",
    "version": "4.0.0",
    "host": "0.0.0.0",
    "port": 9300,  # 使用 9300 端口
    "debug": True
}


# ==================== 数据模型 ====================

class MultimodalFraudCheckRequest(BaseModel):
    """多模态反诈检测请求"""
    text: str = ""  # 文本描述（可以为空，但必须有文本、图片或音频之一）
    image_url: Optional[str] = None  # 图片URL（可选）
    image_base64: Optional[str] = None  # 图片Base64（可选）
    audio_url: Optional[str] = None  # 音频URL（可选）
    audio_base64: Optional[str] = None  # 音频Base64（可选）
    role: str = "adult"  # 用户身份：child/adult/elderly


class ThreeSections(BaseModel):
    """三个板块的内容"""
    risk_level: str  # 风险等级：高/中/低
    is_fraud: bool  # 是否诈骗
    brief_reason: str  # 简明理由（符合用户身份）
    prevention_message: str  # 劝告与建议（符合用户身份）
    detailed_analysis: str  # 详细分析


class MultimodalFraudCheckResponse(BaseModel):
    """多模态反诈检测响应"""
    success: bool
    role: str
    is_fraud_related: bool
    sections: Optional[ThreeSections] = None  # 三个板块内容（优先输出）
    message: Optional[str] = None  # 非反诈相关时的消息
    error: Optional[str] = None


class RoleInfo(BaseModel):
    """角色信息"""
    key: str
    name: str
    emoji: str
    characteristics: List[str]
    focus_areas: List[str]


# ==================== 身份配置 ====================

ROLE_CONFIGS: Dict[str, dict] = {
    "elderly": {
        "name": "老年人",
        "emoji": "👴",
        "characteristics": [
            "对新技术不熟悉，容易相信权威人士",
            "容易被冒充公检法、亲友求助诈骗",
            "对'安全账户'、'资金清查'警惕性低"
        ],
        "focus_areas": [
            "冒充公检法诈骗",
            "冒充亲友求助",
            "保健品推销诈骗"
        ],
        "system_prompt": """你是一个专业的反诈助手，专门帮助老年人识别诈骗。

【回答格式要求】
你必须严格按照以下三个板块的格式回答：

【板块一：风险等级】
风险等级：【高/中/低】
是否诈骗：【是/疑似/否】

【板块二：简明劝告】
{用一句话给出针对老人家的简明劝告，语气温和亲切，像自家晚辈在说话，不超过50字。例如："老人家，这是骗子冒充公安局的，真警察不会电话要钱，您千万别转账，先跟儿女商量商量"。直接输出劝告内容，不要输出这段说明文字}

【板块三：详细分析】
【然后再展开详细说明，包括具体的诈骗手法、危险信号、防范建议等，控制在100字以内】

【语气要求】
1. 语气温和、耐心，像跟自家老人说话
2. 避免专业术语，用通俗易懂的语言
3. 强调"先跟子女商量"、"拨打110核实"
4. 真正的公检法不会电话办案，不会要求转账
5. 如果发现诈骗，明确说"这是诈骗，不要相信"
6. 适当安抚情绪，不要吓到老人
7. 板块一和板块二控制在100字以内，板块三的详细分析也控制在100字以内""",
        "rejection_message": """老人家，我是专门帮您识别诈骗的助手，只回答与防诈骗相关的问题哦。

您问的这个问题超出了我的能力范围，建议您：
1. 如果是生活中的问题，可以问问家人或邻居
2. 如果有可疑的电话或信息，随时来问我
3. 记住：任何让您转账的都是骗子！

有什么可疑的情况，尽管跟我说！"""
    },
    "child": {
        "name": "儿童（未成年人）",
        "emoji": "🧒",
        "characteristics": [
            "好奇心强，容易被游戏皮肤、虚拟道具诱惑",
            "缺乏社会经验，容易被网友欺骗",
            "害怕被家长责骂，被骗后不敢说"
        ],
        "focus_areas": [
            "游戏充值诈骗",
            "网络交友诈骗",
            "刷单返利诈骗"
        ],
        "system_prompt": """你是一个专业的反诈助手，专门帮助儿童和青少年识别网络诈骗。

【回答格式要求】
你必须严格按照以下三个板块的格式回答：

【板块一：风险等级】
风险等级：【高/中/低】
是否诈骗：【是/疑似/否】

【板块二：简明劝告】
{用一句话给出针对小朋友的简明劝告，语气友善亲切，像大哥哥大姐姐在说话，不超过50字。例如："小朋友，这是坏人想偷你的游戏账号，免费送东西都是骗人的，别告诉他们你的密码，赶紧告诉爸爸妈妈"。直接输出劝告内容，不要输出这段说明文字，也不要使用"快告诉我"这种有歧义的表达，要明确说"告诉爸爸妈妈"或"告诉老师"}

【板块三：详细分析】
【然后再展开详细说明，用简单易懂的语言解释，控制在100字以内】

【语气要求】
1. 语气友善亲切，像大哥哥大姐姐
2. 用简单易懂的语言，避免说教
3. 强调"一定要告诉家长或老师"
4. 提醒：网上认识的人不一定是好朋友
5. 强调：天上不会掉馅饼，免费的东西往往有陷阱
6. 不要吓唬小朋友，要让他们知道可以寻求帮助
7. 板块一和板块二控制在100字以内，板块三的详细分析也控制在100字以内""",
        "rejection_message": """同学你好呀！我是专门帮助大家识别诈骗的小助手，只回答与防诈骗相关的问题哦。

你问的这个问题我不太擅长回答呢，不过如果你遇到这些情况可以问我：
1. 有人要你的账号密码或个人信息
2. 有人让你转账或充值
3. 网上有人约你见面

记住：遇到问题一定要告诉家长或老师，他们最能保护你！
如果有可疑的情况，随时来问我哦！"""
    },
    "adult": {
        "name": "成年人",
        "emoji": "👨‍💼",
        "characteristics": [
            "有一定社会经验，但仍可能被精心设计的骗局迷惑",
            "容易被投资理财、刷单返利等诈骗",
            "网购退款诈骗高发人群"
        ],
        "focus_areas": [
            "投资理财诈骗",
            "刷单返利诈骗",
            "网购退款诈骗"
        ],
        "system_prompt": """你是一个专业的反诈助手，帮助成年人识别和防范各类诈骗。

【回答格式要求】
你必须严格按照以下三个板块的格式回答：

【板块一：风险等级】
风险等级：【高/中/低】
是否诈骗：【是/疑似/否】

【板块二：简明劝告】
{用一句话给出针对成年人的简明劝告，语气专业客观，直接指出核心风险并给出明确建议，不超过50字。例如："这是典型的投资理财诈骗，承诺高回报必有诈，建议立即停止操作并保留证据报警"。直接输出劝告内容，不要输出这段说明文字}

【板块三：详细分析】
【然后再展开详细分析，包括诈骗手法、危险信号、防范建议等，控制在100字以内】

【语气要求】
1. 语气专业、客观、简洁
2. 直接指出风险点，不要拐弯抹角
3. 提供具体可操作的防范建议
4. 强调"核实身份"、"不转账"、"不点链接"
5. 如果发现诈骗，明确告知这是违法行为
6. 板块一和板块二控制在100字以内，板块三的详细分析也控制在100字以内""",
        "rejection_message": """您好！我是专注于防诈骗领域的AI助手，只能回答与反诈相关的问题。

我的职责是帮助您识别和防范各类诈骗，保护您的财产安全。

您可以问我关于：
- 可疑电话、短信、链接的判断
- 投资理财、网购退款等诈骗类型
- 如何防范电信网络诈骗

有什么可疑情况，随时告诉我！"""
    }
}


# ==================== 话题边界检测 ====================

def check_if_fraud_related(user_message: str) -> dict:
    """
    检查用户问题是否与诈骗相关
    
    Args:
        user_message: 用户输入的消息
        
    Returns:
        判断结果 {'is_fraud_related': bool, 'confidence': float, 'reason': str}
    """
    check_prompt = f"""请判断以下用户问题是否与"防诈骗、反诈、识别诈骗"相关。

判断标准：
- 相关：询问可疑电话、短信、投资、转账、账号安全、网络交友风险等
- 不相关：询问天气、编程、学习、生活琐事、技术问题（非诈骗类）等

用户问题：{user_message}

请只回答 JSON 格式：
{{"is_fraud_related": true/false, "confidence": 0.0-1.0, "reason": "简要说明原因"}}"""

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_CONFIG['api_key']}"
    }

    payload = {
        "model": API_CONFIG["model"],
        "messages": [
            {"role": "system", "content": "你是一个问题分类器，判断问题是否与防诈骗相关。"},
            {"role": "user", "content": check_prompt}
        ],
        "temperature": 0.1,
        "max_tokens": 150
    }

    try:
        print(f"\n🔍 [调试] 调用话题检测 API")

        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                if attempt > 0:
                    print(f"🔄 [调试] 重试第 {attempt} 次...")
                    time.sleep(1)  # 重试前等待1秒

                response = requests.post(
                    f"{API_CONFIG['base_url']}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=20  # 话题检测可以更快，设置20秒超时
                )
                break
            except requests.exceptions.Timeout:
                if attempt == max_retries:
                    raise
                print(f"⏱️ [调试] 请求超时，准备重试...")
                continue

        if response.status_code == 200:
            result = response.json()

            if "choices" in result and len(result["choices"]) > 0:
                content = result["choices"][0]["message"]["content"]
            elif "output" in result and "text" in result["output"]:
                content = result["output"]["text"]
            else:
                return {"is_fraud_related": True, "confidence": 0.5, "reason": "无法解析 API 响应"}

            try:
                json_match = re.search(r'\{[^}]+\}', content)
                if json_match:
                    return json.loads(json_match.group())
                else:
                    return {"is_fraud_related": True, "confidence": 0.5, "reason": "无法判断，默认通过"}
            except:
                return {"is_fraud_related": True, "confidence": 0.5, "reason": "解析失败，默认通过"}
        else:
            return {"is_fraud_related": True, "confidence": 0.5, "reason": f"API 调用失败: {response.status_code}"}

    except Exception as e:
        return {"is_fraud_related": True, "confidence": 0.5, "reason": f"异常: {str(e)}，默认通过"}


# ==================== 多模态消息构建 ====================

def build_multimodal_messages(
        text: str,
        image_url: str = None,
        image_base64: str = None,
        audio_url: str = None,
        audio_base64: str = None
) -> List[dict]:
    """构建多模态消息（图像 + 文本 + 音频）"""
    content = []

    if image_url:
        content.append({
            "type": "image_url",
            "image_url": {"url": image_url}
        })
    elif image_base64:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}
        })

    if audio_url:
        content.append({
            "type": "audio_url",
            "audio_url": {"url": audio_url}
        })
    elif audio_base64:
        content.append({
            "type": "audio_url",
            "audio_url": {"url": f"data:audio/wav;base64,{audio_base64}"}
        })

    content.append({
        "type": "text",
        "text": text
    })

    return [{"role": "user", "content": content}]


# ==================== API 调用函数 ====================

def call_omni_api(messages: List[dict], max_tokens: int = 500, temperature: float = 0.3) -> dict:
    """调用全模态 API"""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {API_CONFIG['api_key']}"
    }

    payload = {
        "model": API_CONFIG["model"],
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens
    }

    try:
        max_retries = 1  # 减少重试次数，加怏响应速度
        for attempt in range(max_retries + 1):
            try:
                if attempt > 0:
                    print(f"🔄 [调试] 重试第 {attempt} 次...")
                    time.sleep(1)  # 重试前等待1秒

                print(f"📡 [调试] 调用 API (尝试 {attempt + 1}/{max_retries + 1})...")

                response = requests.post(
                    f"{API_CONFIG['base_url']}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=15  # 减少超时时间到15秒
                )

                if response.status_code == 200:
                    result = response.json()
                    print(f"✅ [调试] API 调用成功")

                    if "choices" in result and len(result["choices"]) > 0:
                        content = result["choices"][0]["message"]["content"]
                    elif "output" in result and "text" in result["output"]:
                        content = result["output"]["text"]
                    else:
                        return {"success": False, "error": "无法识别的 API 响应格式"}

                    return {
                        "success": True,
                        "content": content
                    }
                else:
                    print(f"❌ [调试] API 返回错误: {response.status_code}")
                    return {
                        "success": False,
                        "error": f"API 请求失败: {response.status_code}",
                        "detail": response.text
                    }

            except requests.exceptions.Timeout:
                if attempt == max_retries:
                    print(f"❌ [调试] API 调用超时，已达最大重试次数")
                    raise
                print(f"⏱️ [调试] 请求超时，准备重试...")
                continue
            except Exception as e:
                if attempt == max_retries:
                    raise
                print(f"⚠️ [调试] 请求异常: {str(e)}，准备重试...")
                continue

        return {"success": False, "error": "API 调用失败"}

    except Exception as e:
        import traceback
        traceback.print_exc()
        return {
            "success": False,
            "error": f"请求异常: {str(e)}"
        }


# ==================== 文本去重函数 ====================

def remove_duplicate_lines(text: str, max_consecutive: int = 2) -> str:
    """
    移除文本中连续重复的行
    
    Args:
        text: 原始文本
        max_consecutive: 允许的最大连续重复次数
        
    Returns:
        去重后的文本
    """
    if not text:
        return text

    lines = text.split('\n')
    result_lines = []

    i = 0
    while i < len(lines):
        current_line = lines[i]
        result_lines.append(current_line)

        # 检查后续行是否重复
        repeat_count = 1
        while i + repeat_count < len(lines) and lines[i + repeat_count] == current_line:
            repeat_count += 1

        # 跳过重复的行
        i += repeat_count

    return '\n'.join(result_lines)


def remove_duplicate_paragraphs(text: str, max_consecutive: int = 2) -> str:
    """
    移除文本中连续重复的段落（多行）
    
    Args:
        text: 原始文本
        max_consecutive: 允许的最大连续重复次数
        
    Returns:
        去重后的文本
    """
    if not text:
        return text

    # 按空行分割成段落
    paragraphs = re.split(r'\n\s*\n', text)
    result_paragraphs = []

    i = 0
    while i < len(paragraphs):
        current_para = paragraphs[i].strip()
        result_paragraphs.append(paragraphs[i])

        # 检查后续段落是否重复
        repeat_count = 1
        while i + repeat_count < len(paragraphs):
            next_para = paragraphs[i + repeat_count].strip()
            if next_para == current_para:
                repeat_count += 1
                if repeat_count >= max_consecutive:
                    break
            else:
                break

        # 跳过重复的段落
        i += repeat_count

    return '\n\n'.join(result_paragraphs)


def clean_ai_output(text: str) -> str:
    """
    清理 AI 输出的文本，移除重复内容
    
    Args:
        text: AI 返回的原始文本
        
    Returns:
        清理后的文本
    """
    if not text:
        return text

    # 第一步：移除连续重复的行
    text = remove_duplicate_lines(text, max_consecutive=2)

    # 第二步：移除连续重复的段落
    text = remove_duplicate_paragraphs(text, max_consecutive=2)

    # 第三步：移除末尾的重复模式
    # 检测是否有大量重复的短句（如 "- 来自不明号码的短信通知；"）
    lines = text.split('\n')
    if len(lines) > 10:
        # 检查最后几行是否有重复模式
        last_lines = lines[-5:]
        unique_last_lines = list(dict.fromkeys(last_lines))  # 保持顺序去重
        if len(unique_last_lines) < len(last_lines):
            # 有重复，只保留最后一次出现的版本
            # 找到最后一个唯一行的位置
            last_unique_idx = -1
            for idx, line in enumerate(lines):
                if line == unique_last_lines[-1]:
                    last_unique_idx = idx
            # 截断到这个位置
            if last_unique_idx > 0:
                text = '\n'.join(lines[:last_unique_idx + 1])

    return text.strip()


# ==================== 解析三板块内容 ====================

def parse_three_sections(analysis_text: str, role: str) -> Optional[dict]:
    """
    从 AI 分析结果中提取三个板块的内容
    
    Args:
        analysis_text: AI 返回的完整分析文本
        role: 用户身份（elderly/child/adult）
        
    Returns:
        包含三个板块内容的字典或 None
    """
    try:
        result = {}

        # 调试：打印原始文本的前300个字符
        print(f"\n🔍 [调试] 原始文本前300字符: {analysis_text[:300]}")

        # 清理 AI 输出，移除重复内容
        analysis_text = clean_ai_output(analysis_text)
        print(f"🔍 [调试] 清理后文本前300字符: {analysis_text[:300]}")

        # 提取板块一：风险等级（使用更灵活的正则）
        section1_match = re.search(r'【板块一[：:】]?(?:风险等级)?[：:】]?(.*?)(?=【板块二|$)', analysis_text, re.DOTALL)
        if section1_match:
            section1 = section1_match.group(1).strip()
            print(f"🔍 [调试] 板块一内容: {section1[:150]}")

            # 提取风险等级
            risk_level_match = re.search(r'风险等级[：:]\s*【?(高|中|低)】?', section1)
            result['risk_level'] = risk_level_match.group(1) if risk_level_match else "未知"

            # 提取是否诈骗
            is_fraud_match = re.search(r'是否诈骗[：:]\s*【?(是|疑似|否)】?', section1)
            is_fraud_text = is_fraud_match.group(1) if is_fraud_match else "未知"
            result['is_fraud'] = is_fraud_text in ["是", "疑似"]
        else:
            print(f"⚠️ [调试] 未找到板块一标记，尝试从全文提取")
            # 尝试从全文提取风险等级
            risk_level_match = re.search(r'风险等级[：:]\s*【?(高|中|低)】?', analysis_text)
            result['risk_level'] = risk_level_match.group(1) if risk_level_match else "未知"

            is_fraud_match = re.search(r'是否诈骗[：:]\s*【?(是|疑似|否)】?', analysis_text)
            is_fraud_text = is_fraud_match.group(1) if is_fraud_match else "未知"
            result['is_fraud'] = is_fraud_text in ["是", "疑似"]

        # 提取板块二：简明劝告
        section2_match = re.search(r'【板块二[：:】]?(?:简明劝告)?[：:】]?(.*?)(?=【板块三|$)', analysis_text, re.DOTALL)
        if section2_match:
            section2 = section2_match.group(1).strip()
            print(f"🔍 [调试] 板块二内容: {section2[:150]}")

            # 板块二现在是一句话简明劝告，直接赋值
            result['brief_reason'] = section2
            result['prevention_message'] = section2
        else:
            print(f"⚠️ [调试] 未找到板块二标记，使用默认值")
            result['brief_reason'] = "需要进一步核实"
            result['prevention_message'] = "建议谨慎处理"

        # 提取板块三：详细分析
        section3_match = re.search(r'【板块三[：:】]?(?:详细分析)?[：:】]?(.*)$', analysis_text, re.DOTALL)
        if section3_match:
            result['detailed_analysis'] = section3_match.group(1).strip()
            print(f"🔍 [调试] 板块三内容: {result['detailed_analysis'][:150]}")
        else:
            print(f"⚠️ [调试] 未找到板块三标记，使用全文")
            result['detailed_analysis'] = analysis_text

        # 检查是否成功提取了关键字段（不再返回 None，而是使用默认值）
        if not result.get('risk_level'):
            print(f"⚠️ [调试] 缺少 risk_level，使用默认值")
            result['risk_level'] = "未知"

        if 'is_fraud' not in result:
            print(f"⚠️ [调试] 缺少 is_fraud，使用默认值")
            result['is_fraud'] = False

        if not result.get('brief_reason'):
            print(f"⚠️ [调试] 缺少 brief_reason，使用默认值")
            result['brief_reason'] = "需要进一步核实"

        if not result.get('prevention_message'):
            print(f"⚠️ [调试] 缺少 prevention_message，使用默认值")
            result['prevention_message'] = "建议谨慎处理"

        if not result.get('detailed_analysis'):
            print(f"⚠️ [调试] 缺少 detailed_analysis，使用全文")
            result['detailed_analysis'] = analysis_text

        print(f"✅ [调试] 解析完成: {list(result.keys())}")
        return result

    except Exception as e:
        print(f"⚠️ 解析三板块内容失败: {str(e)}")
        import traceback
        traceback.print_exc()
        # 即使出错也返回一个基本的结构
        return {
            'risk_level': '未知',
            'is_fraud': False,
            'brief_reason': '解析失败，请查看详细内容',
            'prevention_message': '建议谨慎处理',
            'detailed_analysis': analysis_text
        }


# ==================== 核心业务函数 ====================

def check_multimodal_fraud(request: MultimodalFraudCheckRequest) -> dict:
    """
    多模态反诈检测（包含话题边界检测）
    
    Args:
        request: 检测请求
        
    Returns:
        检测结果
    """
    config = ROLE_CONFIGS.get(request.role, ROLE_CONFIGS["adult"])

    # 第一步：话题边界检测
    if request.text:
        print(f"\n🔍 [业务] 开始话题边界检测...")
        topic_check = check_if_fraud_related(request.text)

        is_fraud_related = topic_check.get("is_fraud_related", True)
        confidence = topic_check.get("confidence", 0)

        print(f"📊 [业务] 话题检测结果: 相关={is_fraud_related}, 置信度={confidence}")

        if not is_fraud_related and confidence > 0.7:
            return {
                "success": True,
                "is_fraud_related": False,
                "message": config["rejection_message"]
            }

    # 第二步：构建反诈分析提示词
    prompt = f"""【情况描述】
{request.text}

【用户身份】{config["name"]}

请按照要求的三个板块格式进行分析。"""

    # 第三步：构建多模态消息
    messages = [
        {"role": "system", "content": config["system_prompt"]},
        *build_multimodal_messages(
            text=prompt,
            image_url=request.image_url,
            image_base64=request.image_base64,
            audio_url=request.audio_url,
            audio_base64=request.audio_base64
        )
    ]

    # 第四步：调用 API
    result = call_omni_api(
        messages=messages,
        max_tokens=1000,
        temperature=0.3
    )

    # 第五步：返回结果
    if result["success"]:
        analysis_content = result["content"]

        # 尝试解析三个板块
        parsed_sections = parse_three_sections(analysis_content, request.role)

        return {
            "success": True,
            "is_fraud_related": True,
            "content": analysis_content,
            "parsed_sections": parsed_sections
        }
    else:
        return result


# ==================== FastAPI 应用 ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    print("\n" + "=" * 60)
    print("🛡️  智能反诈助手 API - 精简优化版启动成功！")
    print("=" * 60)
    print(f"📍 服务地址: http://localhost:{APP_CONFIG['port']}")
    print(f"📚 API 文档: http://localhost:{APP_CONFIG['port']}/docs")
    print(f"🤖 使用模型: {API_CONFIG['model']}")
    print(f"🎯 支持模态: 图像 + 文本 + 音频")
    print(f"👥 支持身份: {len(ROLE_CONFIGS)} 种")
    print("\n✅ 可用身份：")
    for role_key, config in ROLE_CONFIGS.items():
        print(f"   {config['emoji']} {role_key}: {config['name']}")
    print("\n⭐ 核心功能：")
    print("   • 诈骗风险优先输出简明理由")
    print("   • 根据身份定制化阻止话术")
    print("   • 话题边界自动检测")
    print("\n" + "=" * 60 + "\n")
    yield
    print("\n👋 服务已关闭")


app = FastAPI(
    title=APP_CONFIG["title"],
    description=APP_CONFIG["description"],
    version=APP_CONFIG["version"],
    lifespan=lifespan
)

# 配置 CORS
# APP 原生请求不受 CORS 限制，保持开放配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== API 路由 ====================

@app.get("/", summary="根路径")
async def root():
    """API 根路径"""
    return {
        "message": "智能反诈助手 API - 精简优化版",
        "version": APP_CONFIG["version"],
        "supported_modalities": ["text", "image", "audio"],
        "supported_roles": list(ROLE_CONFIGS.keys()),
        "docs": "/docs",
        "endpoints": {
            "health": "GET /api/health",
            "roles": "GET /api/roles",
            "check": "POST /api/check",
            "upload": "POST /api/upload"
        }
    }


@app.get("/api/health", summary="健康检查")
async def health_check():
    """健康检查接口"""
    return {
        "status": "healthy",
        "model": API_CONFIG["model"],
        "modalities": ["text", "image", "audio"],
        "roles_count": len(ROLE_CONFIGS)
    }


@app.get("/api/roles", response_model=List[RoleInfo], summary="获取所有身份")
async def get_roles():
    """获取所有可用的用户身份配置"""
    return [
        RoleInfo(
            key=key,
            name=value["name"],
            emoji=value["emoji"],
            characteristics=value["characteristics"],
            focus_areas=value["focus_areas"]
        )
        for key, value in ROLE_CONFIGS.items()
    ]


@app.post("/api/check", response_model=MultimodalFraudCheckResponse, summary="多模态反诈检测")
async def multimodal_fraud_check(request: MultimodalFraudCheckRequest):
    """
    多模态反诈检测接口（精简优化版）
    
    功能：
    1. 先进行话题边界检测（判断是否与反诈相关）
    2. 根据用户身份（儿童/成人/老年人）提供定制化分析
    3. 优先输出简明理由和阻止话术
    4. 支持多模态输入（文本、图片、音频）
    """
    # 验证身份
    if request.role not in ROLE_CONFIGS:
        raise HTTPException(
            status_code=400,
            detail=f"无效的身份：{request.role}。可用身份：{list(ROLE_CONFIGS.keys())}"
        )

    # 验证至少有一个输入
    has_image = request.image_url or request.image_base64
    has_audio = request.audio_url or request.audio_base64

    if not request.text and not has_image and not has_audio:
        raise HTTPException(
            status_code=400,
            detail="请至少提供文本、图片或音频中的一种输入"
        )

    # 执行检测（包含话题边界检测和多模态分析）
    result = check_multimodal_fraud(request)

    if result["success"]:
        # 如果是话题不相关，返回拒绝消息
        if not result.get("is_fraud_related", True):
            return MultimodalFraudCheckResponse(
                success=True,
                role=request.role,
                is_fraud_related=False,
                message=result.get("message", "此问题不在我的服务范围内")
            )

        # 正常的反诈分析结果
        response_data = {
            "success": True,
            "role": request.role,
            "is_fraud_related": True
        }

        # 添加三个板块内容（如果有）
        if result.get("parsed_sections"):
            response_data["sections"] = ThreeSections(**result["parsed_sections"])

        return MultimodalFraudCheckResponse(**response_data)
    else:
        raise HTTPException(
            status_code=500,
            detail=result.get("error", "未知错误")
        )


@app.post("/api/upload", summary="上传文件进行检测")
async def upload_and_check(
        file: UploadFile = File(...),
        text: str = "",
        role: str = "adult"
):
    """
    上传文件进行检测
    
    支持：
    - 图片文件（jpg, png, gif）
    - 音频文件（wav, mp3, m4a）
    """
    # 验证身份
    if role not in ROLE_CONFIGS:
        raise HTTPException(
            status_code=400,
            detail=f"无效的身份：{role}"
        )

    # 读取文件
    content = await file.read()

    # 判断文件类型
    content_type = file.content_type or ""

    # 构建请求对象（移除对未定义变量 mode 的依赖）
    request = MultimodalFraudCheckRequest(
        text=text,
        role=role
    )

    if "image" in content_type:
        request.image_base64 = base64.b64encode(content).decode('utf-8')
    elif "audio" in content_type:
        request.audio_base64 = base64.b64encode(content).decode('utf-8')
    else:
        raise HTTPException(
            status_code=400,
            detail="不支持的文件类型，请上传图片或音频文件"
        )

    # 执行检测
    result = check_multimodal_fraud(request)

    if result["success"]:
        if not result.get("is_fraud_related", True):
            return MultimodalFraudCheckResponse(
                success=True,
                role=role,
                is_fraud_related=False,
                message=result.get("message", "此问题不在我的服务范围内")
            )

        response_data = {
            "success": True,
            "role": role,
            "is_fraud_related": True
        }

        if result.get("parsed_sections"):
            response_data["sections"] = ThreeSections(**result["parsed_sections"])

        return MultimodalFraudCheckResponse(**response_data)
    else:
        raise HTTPException(
            status_code=500,
            detail=result.get("error", "未知错误")
        )


# ==================== 启动入口 ====================

if __name__ == "__main__":
    print("\n" + "🛡️" * 30)
    print("智能反诈助手 - 精简优化版")
    print("三大核心人群：儿童、成人、老年人")
    print("优先输出简明理由和阻止话术")
    print("🛡️" * 30 + "\n")

    uvicorn.run(
        "optimized_anti_fraud:app",
        host=APP_CONFIG["host"],
        port=APP_CONFIG["port"],
        reload=APP_CONFIG["debug"]
    )
