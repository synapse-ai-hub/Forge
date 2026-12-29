# Modified by SYNAPSE AI SAS from Anthropic's pdf skill (Apache-2.0). See NOTICE and LICENSE.txt in this folder.
import os
import sys

import pypdfium2 as pdfium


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
        pdf = pdfium.PdfDocument(pdf_path)
        try:
            for index in range(len(pdf)):
                page = pdf[index]
                try:
                    scale = 200 / 72
                    width, height = page.get_size()
                    longest = max(width, height) * scale
                    if longest > max_dim:
                        scale *= max_dim / longest
                    image = page.render(scale=scale).to_pil()
                finally:
                    page.close()
                image_path = os.path.join(output_dir, f"page_{index + 1}.png")
                image.save(image_path)
                image_paths.append(image_path)
                print(f"Saved page {index + 1} as {image_path} (size: {image.width}x{image.height})")
        finally:
            pdf.close()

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
