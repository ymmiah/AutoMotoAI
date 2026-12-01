import 'package:flutter_test/flutter_test.dart';

import 'package:mewlith_mobile/api.dart';

void main() {
  test('provider ids match the Mewlith v4 server registry', () {
    expect(providerIds, ['nim', 'gemini', 'groq', 'openrouter', 'openai', 'claude']);
  });
}
