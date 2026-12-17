# -*- coding: utf-8 -*-
"""一键入口：解析状态标签 -> 构建模板 -> 自动标定 -> 视频检测 -> 生成报告。

用法：
    python main.py              按 config.json 运行
    python main.py --frames <目录>  把图片目录当作帧序列检测（调试用）
"""
import os
import numpy as np
import sys
import json
import datetime

import core
import state_parser
import templates
import calibrate
import detector
import video
import report
import enhance
import augment
import state_rules
import cabinets
import breaker
import cabinet_track


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve(base, p):
    if not p:
        return p
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(base, p))


def enhance_frames(frames, enh_cfg):
    """对帧序列做增强，返回 (增强后frames, 原frames)。未启用时原样返回。"""
    if not enh_cfg.get("enabled", False):
        return frames, None
    out = [(t, idx, enhance.enhance_gray(g, enh_cfg)) for t, idx, g in frames]
    return out, frames


def save_preview(orig_frames, enh_frames, out_dir, tag, n=4):
    """保存若干“原图|增强后”并排对比图。"""
    if not orig_frames or not enh_frames:
        return
    pdir = os.path.join(out_dir, "增强预览")
    os.makedirs(pdir, exist_ok=True)
    step = max(1, len(orig_frames) // n)
    for k in range(n):
        i = min(k * step, len(orig_frames) - 1)
        img = enhance.side_by_side(orig_frames[i][2], enh_frames[i][2])
        core.save_image(img, os.path.join(pdir, "%s_第%03d帧.jpg" % (tag, i + 1)))


def detect_cabinets_in_video(frames, cab_template, cab_cfg, det, out_dir, tag):
    """检测视频中的柜子并输出每个柜子的状态。返回柜子结果列表（未启用返回 None）。"""
    if not cab_cfg.get("enabled", False):
        return None
    if not frames:
        return []
    fh, fw = frames[0][2].shape

    fixed = cab_cfg.get("固定面板区域")
    if fixed:
        # 支持单个 [x0,y0,x1,y1] 或多个 [[x0,y0,x1,y1], ...]（归一化坐标）
        if len(fixed) == 4 and not isinstance(fixed[0], (list, tuple)):
            fixed = [fixed]
        cab_list = []
        for i, box in enumerate(fixed):
            x0f, y0f, x1f, y1f = [float(v) for v in box]
            bbox = [int(y0f * fh), int(x0f * fw), int(y1f * fh), int(x1f * fw)]
            cab_list.append({
                "id": "柜%d" % (i + 1), "bbox": bbox,
                "cy": (bbox[0] + bbox[2]) // 2, "cx": (bbox[1] + bbox[3]) // 2,
                "th": bbox[2] - bbox[0], "tw": bbox[3] - bbox[1],
                "n_frames": len(frames), "score": 1.0,
            })
    else:
        if cab_template is None:
            return None
        peaks_per_frame = []
        for t, idx, g in frames:
            peaks = cabinets.detect_cabinet_regions(g, cab_template, cab_cfg)
            peaks_per_frame.append((t, peaks))
        cab_list = cabinets.track_cabinets(peaks_per_frame, frames[0][2].shape, cab_cfg)
        if not cab_list:
            print("        未检测到可定位的独立柜子（画面与柜面模板差异大或参数需调整）")
            return []
    if cab_cfg.get("保存预览图", True):
        pdir = os.path.join(out_dir, "柜子定位预览")
        os.makedirs(pdir, exist_ok=True)
        cabinets.draw_boxes(frames[0][2], cab_list, os.path.join(pdir, tag + ".jpg"))
    # 柜子状态变化慢，抽稀帧再检测（省时）
    max_cab_frames = int(cab_cfg.get("柜子采样帧数", 15))
    step = max(1, len(frames) // max_cab_frames)
    sampled = frames[::step][:max_cab_frames]
    for cab in cab_list:
        cab_frames = [(t, idx, cabinets.crop_region(g, cab)) for t, idx, g in sampled]
        fr = det.detect_frames(cab_frames)
        for r in fr:
            state_rules.enrich_frame(r)
        tl = detector.build_timeline(fr)
        s = detector.summarize_timeline(fr, tl)
        s.update(state_rules.summarize_extra(fr))
        cab["frames"] = fr
        cab["timeline"] = tl
        cab["summary"] = s
    return cab_list


def run(cfg, here):
    sta_dir = resolve(here, cfg.get("状态位置视图目录", "../状态位置视图"))
    std_dir = resolve(here, cfg.get("标准面板目录", "../标准面板"))
    vid_dir = resolve(here, cfg.get("待检测视频目录", "../待检测视频"))
    out_dir = resolve(here, cfg.get("输出目录", "output"))
    data_dir = resolve(here, cfg.get("数据目录", "data"))

    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)

    print("[1/5] 解析状态标签 ...")
    state_labels = state_parser.parse_directory(sta_dir)
    with open(os.path.join(data_dir, "state_labels.json"), "w", encoding="utf-8") as f:
        json.dump(state_labels, f, ensure_ascii=False, indent=1)
    with open(os.path.join(data_dir, "state_rules.json"), "w", encoding="utf-8") as f:
        json.dump(state_rules.build_rules_report(state_labels), f, ensure_ascii=False, indent=1)
    print("      共解析 %d 张状态标注图 -> data/state_labels.json, data/state_rules.json" % len(state_labels))

    print("[2/5] 构建模板库并做数据扩充 ...")
    lib = templates.build_templates(sta_dir, std_dir,
                                    work_dim=int(cfg.get("工作分辨率", 384)))
    aug_cfg = cfg.get("数据扩充", {})
    variants = augment.build_variants(lib["templates"], aug_cfg,
                                      match_dim=int(cfg.get("匹配分辨率", 256)))
    print("      基础模板 %d 张 -> 变体 %d 个（数据扩充：%s）" % (
        len(lib["templates"]), len(variants),
        "开启" if aug_cfg.get("enabled") else "关闭"))

    print("[3/5] 自动标定指示灯区域 ...")
    calib_info = None
    if cfg.get("执行自动标定", True):
        try:
            regions, heatmap, _ = calibrate.calibrate(
                sta_dir, data_dir, calib_dim=int(cfg.get("标定分辨率", 900)))
            calib_info = {"区域数量": len(regions), "热力图": heatmap}
            print("      发现 %d 个候选变化区域 -> data/indicator_regions.json" % len(regions))
        except Exception as e:
            calib_info = {"error": str(e)}
            print("      标定失败（不影响检测）：%s" % e)

    print("[4/5] 检测视频 ...")
    det = detector.Detector(variants, cfg)
    interval = float(cfg.get("采样间隔秒", 0.5))
    max_dim = int(cfg.get("视频帧最大尺寸", 640))
    ffmpeg = cfg.get("ffmpeg路径") or os.environ.get("FFMPEG_PATH") or video.find_ffmpeg()

    enh_cfg = cfg.get("图像增强", {})
    cab_cfg = cfg.get("柜子检测", {})
    video_types = cfg.get("视频类型", {})
    bcfg = cfg.get("断路器检测", {})
    bdet = breaker.BreakerDetector(
        resolve(here, bcfg.get("分位参考", "data/分位参考.jpg")),
        resolve(here, bcfg.get("合位参考", "data/合位参考.jpg")),
        resolve(here, bcfg.get("指针参考", "data/指针参考.jpg")),
    ) if bcfg else None
    cab_template = None
    if cab_cfg.get("enabled", True):
        _exp = cab_cfg.get("柜面模板", "") or None
        if _exp and not os.path.isabs(_exp):
            _exp = resolve(here, _exp)
        cab_template = cabinets.load_cabinet_template(
            std_dir, ref_width=int(cab_cfg.get("参考宽度", 320)),
            explicit_path=_exp)
    videos_out = []
    video_files = video.list_videos(vid_dir)
    if not video_files:
        print("      未在 %s 找到视频文件" % vid_dir)
    for vp in video_files:
        vname = os.path.basename(vp)
        print("      处理 %s ..." % vname)
        frames = list(video.iter_video_frames(vp, interval=interval,
                                              max_dim=max_dim, ffmpeg_path=ffmpeg))
        if not frames:
            print("        无法读取帧，跳过")
            continue
        frames, orig = enhance_frames(frames, enh_cfg)
        # 断路器视频：单独处理（跟踪装置 + 箭头方向判分合）
        if video_types.get(vname) == "断路器" and bdet:
            init_box = bcfg.get("初始区域", {}).get(vname)
            if init_box:
                tracked = bdet.track(frames, init_box)
                bsum = bdet.summarize(tracked)
                videos_out.append({
                    "video": vname, "path": vp, "n_frames": len(frames),
                    "类型": "断路器", "断路器状态": bsum.get("判定"),
                    "箭头朝上帧": bsum.get("箭头朝上帧"), "箭头朝下帧": bsum.get("箭头朝下帧"),
                    "平均箭头位置": bsum.get("平均箭头位置"),
                    "frames": [], "timeline": [], "summary": bsum,
                    "n_cabinets": 0, "cabinets": [],
                })
                print("        断路器状态判定：%s（箭头朝上帧=%s，朝下帧=%s）" % (
                    bsum.get("判定"), bsum.get("箭头朝上帧"), bsum.get("箭头朝下帧")))
                continue
        if orig is not None and enh_cfg.get("保存预览图", False):
            save_preview(orig, frames, out_dir, os.path.splitext(vname)[0])
        fr = det.detect_frames(frames)
        for r in fr:
            state_rules.enrich_frame(r)
        tl = detector.build_timeline(fr)
        s = detector.summarize_timeline(fr, tl)
        s.update(state_rules.summarize_extra(fr))
        cab_list = detect_cabinets_in_video(frames, cab_template, cab_cfg, det,
                                             out_dir, os.path.splitext(vname)[0])
        # 镜头平移场景：世界坐标聚类计数
        pan_count = 0
        pan_clusters = []
        try:
            frames_fine = list(video.iter_video_frames(vp, interval=0.25,
                                                       max_dim=max_dim, ffmpeg_path=ffmpeg))
            dets = cabinet_track.detect_panels_world(
                frames_fine, resolve(here, "data/柜面板模板640.jpg"))
            pan_clusters = cabinet_track.cluster_panels(dets)
            pan_count = len(pan_clusters)
            s["柜子计数"] = pan_count
            print("        镜头平移柜子计数：%d 个" % pan_count)
            # 逐柜读状态：裁面板 -> 旋转90度(竖转横) -> 匹配19状态图
            pan_states = []
            for ci, cl in enumerate(pan_clusters):
                fi = cl["frame_idx"]; x = cl["x"]; y = cl["y"]
                g = frames_fine[fi][2]
                h, w = 50, 36
                y0 = max(0, y - h // 2); x0 = max(0, x - w // 2)
                crop = g[y0:y0 + h, x0:x0 + w]
                if crop.shape[0] < 10 or crop.shape[1] < 10:
                    continue
                rot = np.rot90(crop)  # 竖版转横版
                best, score, _, _ = det.detect_frame(rot)
                pan_states.append({"id": "柜%d" % (ci + 1), "state": best["summary"],
                                   "score": round(float(score), 2), "x": int(x), "y": int(y)})
            for st in pan_states:
                print("        %s: %s (score=%.2f)" % (st["id"], st["state"][:28], st["score"]))
            s["柜子状态列表"] = pan_states
        except Exception as e:
            print("        柜子计数失败：%s" % e)
        videos_out.append({
            "video": vname, "path": vp, "n_frames": len(fr),
            "frames": fr, "timeline": tl, "summary": s,
            "n_cabinets": len(cab_list) if cab_list is not None else 0,
            "cabinets": cab_list if cab_list is not None else [],
            "柜子计数": pan_count,
        })
        print("        帧数 %d，异常 %d，告警 %d，主状态：%s" % (
            len(fr), s.get("异常帧数", 0), s.get("告警帧数", 0), s["主状态"]))
        if cab_list:
            line = "、" .join("%s=%s" % (c["id"], c["summary"].get("主状态", "—")) for c in cab_list)
            print("        柜子共 %d 个：%s" % (len(cab_list), line))

    print("[5/5] 生成报告 ...")
    results = {
        "config": cfg,
        "state_labels": state_labels,
        "calibration": calib_info,
        "videos": videos_out,
        "generated_at": datetime.datetime.now().isoformat(),
    }
    paths = report.generate_all(results, out_dir, cfg)
    for p in paths:
        print("      已生成：", p)
    print("完成。")
    return results


def run_frames_dir(frame_dir, cfg, here):
    """把图片文件夹当作帧序列检测。"""
    out_dir = resolve(here, cfg.get("输出目录", "output"))
    data_dir = resolve(here, cfg.get("数据目录", "data"))
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(data_dir, exist_ok=True)
    sta_dir = resolve(here, cfg.get("状态位置视图目录", "../状态位置视图"))
    std_dir = resolve(here, cfg.get("标准面板目录", "../标准面板"))

    state_labels = state_parser.parse_directory(sta_dir)
    lib = templates.build_templates(sta_dir, std_dir,
                                    work_dim=int(cfg.get("工作分辨率", 384)))
    aug_cfg = cfg.get("数据扩充", {})
    variants = augment.build_variants(lib["templates"], aug_cfg,
                                      match_dim=int(cfg.get("匹配分辨率", 256)))
    det = detector.Detector(variants, cfg)
    max_dim = int(cfg.get("视频帧最大尺寸", 640))
    frames = [(float(i), i, g) for i, g in video.iter_image_folder(frame_dir, max_dim=max_dim)]
    enh_cfg = cfg.get("图像增强", {})
    frames, _orig = enhance_frames(frames, enh_cfg)
    fr = det.detect_frames(frames)
    for r in fr:
        state_rules.enrich_frame(r)
    tl = detector.build_timeline(fr)
    s = detector.summarize_timeline(fr, tl)
    s.update(state_rules.summarize_extra(fr))
    results = {
        "config": cfg,
        "state_labels": state_labels,
        "videos": [{"video": os.path.basename(frame_dir), "path": frame_dir,
                    "n_frames": len(fr), "frames": fr, "timeline": tl, "summary": s,
                    "n_cabinets": 0, "cabinets": []}],
        "generated_at": datetime.datetime.now().isoformat(),
    }
    paths = report.generate_all(results, out_dir, cfg)
    for p in paths:
        print("已生成：", p)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    cfg = load_config(os.path.join(here, "config.json"))
    paths_file = os.path.join(here, "路径配置.json")
    if os.path.exists(paths_file):
        for k, v in load_config(paths_file).items():
            if not k.startswith("_"):
                cfg[k] = v
    if "--frames" in sys.argv:
        i = sys.argv.index("--frames")
        frame_dir = sys.argv[i + 1] if i + 1 < len(sys.argv) else None
        if not frame_dir:
            print("请提供帧目录：python main.py --frames <目录>")
            return
        run_frames_dir(frame_dir, cfg, here)
    else:
        run(cfg, here)


if __name__ == "__main__":
    main()
