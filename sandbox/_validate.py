import unittest
from app import build_app

class TestGradioConstruction(unittest.TestCase):
    def test_app_constructs(self):
        """Verify that the Gradio Blocks object constructs without raising an exception."""
        try:
            app = build_app()
            self.assertIsNotNone(app, "The build_app() function should return a Gradio Blocks instance.")
        except Exception as e:
            self.fail(f"Gradio app failed to construct: {e}")

if __name__ == "__main__":
    unittest.main()
