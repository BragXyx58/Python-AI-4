import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import pyodbc
from PIL import Image, ImageDraw

CONN_STR = (
    r'DRIVER={SQL Server};'
    r'SERVER=DESKTOP-72PPb63\SQLEXPRESS;'
    r'DATABASE=QABotDB;'
    r'Trusted_Connection=yes;'
)


def get_db_templates():
    templates = {}
    try:
        conn = pyodbc.connect(CONN_STR)
        cursor = conn.cursor()
        cursor.execute("SELECT Name, Pattern FROM SymbolTemplates")
        rows = cursor.fetchall()
        for row in rows:
            name = row[0]
            grid = []
            for i in range(0, 25, 5):
                line_str = row[1][i:i + 5]
                grid.append([int(ch) for ch in line_str])
            templates[name] = grid
        conn.close()
    except Exception:
        return {}
    return templates


def load_image_to_grid(image_path):
    try:
        img = Image.open(image_path).convert('L')
        width, height = img.size
        grid = []
        threshold = 128
        for y in range(height):
            row = []
            for x in range(width):
                pixel = img.getpixel((x, y))
                row.append(1 if pixel > threshold else 0)
            grid.append(row)
        return grid, width, height
    except Exception:
        return [], 0, 0


def find_all_objects(grid):
    h = len(grid)
    w = len(grid[0])
    visited = set()
    found_objects = []

    for y in range(h):
        for x in range(w):
            if grid[y][x] == 1 and (x, y) not in visited:
                min_x, max_x = x, x
                min_y, max_y = y, y
                queue = [(x, y)]
                visited.add((x, y))

                while queue:
                    curr_x, curr_y = queue.pop(0)
                    min_x = min(min_x, curr_x)
                    max_x = max(max_x, curr_x)
                    min_y = min(min_y, curr_y)
                    max_y = max(max_y, curr_y)

                    neighbors = [
                        (curr_x + 1, curr_y), (curr_x - 1, curr_y),
                        (curr_x, curr_y + 1), (curr_x, curr_y - 1)
                    ]

                    for nx, ny in neighbors:
                        if 0 <= nx < w and 0 <= ny < h:
                            if grid[ny][nx] == 1 and (nx, ny) not in visited:
                                visited.add((nx, ny))
                                queue.append((nx, ny))

                found_objects.append((min_x, min_y, max_x, max_y))
    return found_objects


def merge_close_objects(bboxes, threshold=5):
    if not bboxes:
        return []

    merged = True
    while merged:
        merged = False
        new_bboxes = []
        skip_indices = set()

        for i in range(len(bboxes)):
            if i in skip_indices:
                continue

            cur_x1, cur_y1, cur_x2, cur_y2 = bboxes[i]

            for j in range(i + 1, len(bboxes)):
                if j in skip_indices:
                    continue

                other_x1, other_y1, other_x2, other_y2 = bboxes[j]
                overlap_x = (min(cur_x2, other_x2) + threshold) >= (max(cur_x1, other_x1) - threshold)
                overlap_y = (min(cur_y2, other_y2) + threshold) >= (max(cur_y1, other_y1) - threshold)

                if overlap_x and overlap_y:
                    cur_x1 = min(cur_x1, other_x1)
                    cur_y1 = min(cur_y1, other_y1)
                    cur_x2 = max(cur_x2, other_x2)
                    cur_y2 = max(cur_y2, other_y2)

                    skip_indices.add(j)
                    merged = True

            new_bboxes.append((cur_x1, cur_y1, cur_x2, cur_y2))

        bboxes = new_bboxes

    return bboxes


def extract_sprite(grid, bbox):
    min_x, min_y, max_x, max_y = bbox
    sprite = []
    for y in range(min_y, max_y + 1):
        row = []
        for x in range(min_x, max_x + 1):
            row.append(grid[y][x])
        sprite.append(row)
    return sprite


def scale_to_5x5(sprite):
    src_h = len(sprite)
    src_w = len(sprite[0])
    new_sprite = []
    for r in range(5):
        new_row = []
        for c in range(5):
            src_r = int((r + 0.5) * src_h / 5)
            src_c = int((c + 0.5) * src_w / 5)
            src_r = min(src_r, src_h - 1)
            src_c = min(src_c, src_w - 1)
            new_row.append(sprite[src_r][src_c])
        new_sprite.append(new_row)
    return new_sprite


def identify_and_measure(input_5x5, db_templates):
    best_name = "Unknown"
    best_template = None
    min_diff = float('inf')

    for name, tmpl in db_templates.items():
        diff = 0
        for r in range(5):
            for c in range(5):
                if input_5x5[r][c] != tmpl[r][c]:
                    diff += 1

        if diff < min_diff:
            min_diff = diff
            best_name = name
            best_template = tmpl

    if best_template is None:
        return "Unknown", [[0] * 5] * 5, 0

    added_pixels = 0
    for r in range(5):
        for c in range(5):
            if input_5x5[r][c] == 0 and best_template[r][c] == 1:
                added_pixels += 1

    return best_name, best_template, added_pixels


class ReconstructorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Bruh")
        self.root.geometry("1000x650")
        self.result_grid = None
        self.img_dims = (256, 256)

        self.templates = get_db_templates()
        if not self.templates:
            messagebox.showerror("Error", "DB Connection Failed")

        top_frame = tk.Frame(root, pady=10)
        top_frame.pack(fill=tk.X)

        self.btn_load = tk.Button(top_frame, text="Загрузить изображение", command=self.process_image,
                                  font=("Arial", 11))
        self.btn_load.pack(side=tk.LEFT, padx=20)

        self.btn_save = tk.Button(top_frame, text="Сохранить результат", command=self.save_result, font=("Arial", 11),
                                  state=tk.DISABLED)
        self.btn_save.pack(side=tk.LEFT, padx=20)

        center_frame = tk.Frame(root)
        center_frame.pack(expand=True, fill=tk.BOTH, padx=10, pady=10)

        frame_left = tk.Frame(center_frame)
        frame_left.pack(side=tk.LEFT, expand=True, fill=tk.BOTH)
        tk.Label(frame_left, text="Исходное изображение", font=("Arial", 10, "bold")).pack()
        self.canvas_orig = tk.Canvas(frame_left, bg="black", width=256, height=256)
        self.canvas_orig.pack(pady=5)

        frame_right = tk.Frame(center_frame)
        frame_right.pack(side=tk.RIGHT, expand=True, fill=tk.BOTH)
        tk.Label(frame_right, text="Результат ИИ", font=("Arial", 10, "bold")).pack()
        self.canvas_res = tk.Canvas(frame_right, bg="#111", width=256, height=256)
        self.canvas_res.pack(pady=5)

        self.log_area = scrolledtext.ScrolledText(root, height=10, state='disabled', font=("Consolas", 10))
        self.log_area.pack(fill=tk.X, padx=10, pady=10)

    def log(self, text):
        self.log_area.config(state='normal')
        self.log_area.insert(tk.END, text + "\n")
        self.log_area.see(tk.END)
        self.log_area.config(state='disabled')

    def draw_grid_on_canvas(self, canvas, grid, color="white"):
        canvas.delete("all")
        h = len(grid)
        w = len(grid[0])

        scale = 1
        if w < 256 and h < 256:
            scale = min(256 // w, 256 // h)

        for y in range(h):
            for x in range(w):
                if grid[y][x] == 1:
                    canvas.create_rectangle(
                        x * scale, y * scale, (x + 1) * scale, (y + 1) * scale,
                        fill=color, outline=""
                    )

    def process_image(self):
        file_path = filedialog.askopenfilename(filetypes=[("Images", "*.png;*.jpg;")])
        if not file_path:
            return

        raw_grid, w, h = load_image_to_grid(file_path)
        if not raw_grid:
            return

        self.img_dims = (w, h)
        self.draw_grid_on_canvas(self.canvas_orig, raw_grid, color="white")

        raw_objects = find_all_objects(raw_grid)
        self.log("-" * 30)
        self.log(f"Найдено фрагментов: {len(raw_objects)}")
        objects = merge_close_objects(raw_objects, threshold=5)
        self.log(f"После склеивания (Merge): {len(objects)} объектов")

        result_grid = [[0 for _ in range(w)] for _ in range(h)]
        total_restored_pixels = 0
        TARGET_SIZE = 5

        for i, bbox in enumerate(objects):
            min_x, min_y, max_x, max_y = bbox

            sprite = extract_sprite(raw_grid, bbox)
            norm_5x5 = scale_to_5x5(sprite)

            name, tmpl_5x5, added_count = identify_and_measure(norm_5x5, self.templates)
            self.log(f"Объект #{i + 1}: Определен как '{name}'")

            center_x = (min_x + max_x) // 2
            center_y = (min_y + max_y) // 2

            start_x = center_x - (TARGET_SIZE // 2)
            start_y = center_y - (TARGET_SIZE // 2)

            for ry in range(TARGET_SIZE):
                for rx in range(TARGET_SIZE):
                    t_y = int(ry * 5 / TARGET_SIZE)
                    t_x = int(rx * 5 / TARGET_SIZE)

                    pixel = tmpl_5x5[min(t_y, 4)][min(t_x, 4)]

                    if pixel == 1:
                        draw_y = start_y + ry
                        draw_x = start_x + rx

                        if 0 <= draw_y < h and 0 <= draw_x < w:
                            result_grid[draw_y][draw_x] = 1
                            if raw_grid[draw_y][draw_x] == 0:
                                total_restored_pixels += 1

        self.result_grid = result_grid
        self.draw_grid_on_canvas(self.canvas_res, result_grid, color="#FFFFFF")
        self.btn_save.config(state=tk.NORMAL)
        self.log(f"Готово.")

    def save_result(self):
        if not self.result_grid:
            return

        file_path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG files", "*.png")])
        if not file_path:
            return

        w, h = self.img_dims
        img = Image.new('RGB', (w, h), color='black')
        draw = ImageDraw.Draw(img)

        for y in range(h):
            for x in range(w):
                if self.result_grid[y][x] == 1:
                    draw.point((x, y), fill=(0, 255, 0))

        img.save(file_path)
        messagebox.showinfo("Saved", f"Изображение сохранено:\n{file_path}")


if __name__ == "__main__":
    root = tk.Tk()
    app = ReconstructorApp(root)
    root.mainloop()