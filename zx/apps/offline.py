"""Small deterministic proposal space. Holdouts and transaction replay stay in UCIR."""

from fractions import Fraction


class Affine:
    model = "local-affine-v1"
    limit = 1
    calls = 0

    def ask(self, prompt, **kwargs):
        self.calls += 1
        examples = prompt["examples"]
        candidates = []
        for name in sorted(examples[0]["args"]):
            pairs = [(row["args"][name], row["expected"]) for row in examples]
            if any(type(x) is not int or type(y) is not int for x, y in pairs):
                continue
            x, y = pairs[0]
            other = next(((a, b) for a, b in pairs if a != x), None)
            if not other:
                continue
            slope = Fraction(other[1] - y, other[0] - x)
            offset = y - slope * x
            if (
                slope.denominator != 1
                or max(abs(slope), abs(offset)) > 10**12
                or any(slope * a + offset != b for a, b in pairs)
            ):
                continue
            nodes = [{"op": "arg", "value": name, "inputs": []}]
            for op, constant, identity in [("*", slope, 1), ("+", offset, 0)]:
                if constant != identity:
                    i = len(nodes)
                    nodes.extend(
                        [
                            {"op": "int", "value": str(constant), "inputs": []},
                            {"op": op, "value": "", "inputs": [i - 1, i]},
                        ]
                    )
            candidates.append(nodes)
        if len(candidates) != 1:
            return {"action": "abstain", "nodes": []}
        return {"action": "propose", "nodes": candidates[0]}
