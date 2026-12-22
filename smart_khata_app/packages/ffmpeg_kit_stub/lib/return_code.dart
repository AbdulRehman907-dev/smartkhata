class ReturnCode {
  ReturnCode(this._value);
  final int _value;
  int getValue() => _value;
  static bool isSuccess(ReturnCode? code) => code?._value == 0;
  static bool isCancel(ReturnCode? code) => code?._value == 255;
}
