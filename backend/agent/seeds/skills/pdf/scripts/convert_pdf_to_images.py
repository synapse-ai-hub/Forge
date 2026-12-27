import os
import sys

import pymupdf


def convert_pdf_to_images(pdf_path, output_dir, max_dim=1000):
    """Convert each page of a PDF into a PNG image file.

    Args:
        pdf_path: Path to the input PDF file.
        output_dir: Directory where the images will be saved.
        max_dim: Maximum size (in pixels) of the longest side of each image.

    Returns:
        List of paths to the created image files.
    """
    try:
        os.makedirs(output_dir, exist_ok=True)

        image_paths = []
        with pymupdf.open(pdf_path) as doc:
            for index, page in enumerate(doc, start=1):
                scale = 200 / 72
                longest = max(page.rect.width, page.rect.height) * scale
                if longest > max_dim:
                    scale *= max_dim / longest
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
                image_path = os.path.join(output_dir, f"page_{index}.png")
                pixmap.save(image_path)
                image_paths.append(image_path)
                print(f"Saved page {index} as {image_path} (size: {pixmap.width}x{pixmap.height})")

        print(f"Converted {len(image_paths)} pages to PNG images")
        return image_paths
    except Exception as error:
        print(f"Failed to convert PDF to images: {error}")
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: convert_pdf_to_images.py [input pdf] [output directory]")
        sys.exit(1)
    convert_pdf_to_images(sys.argv[1], sys.argv[2])
